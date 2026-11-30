"""The Qt desktop: a local archive workspace with asynchronous operations."""
import ctypes
import os
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, pyqtSignal, QSize, QRect
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider,
    QSpinBox, QSplitter, QStackedWidget, QSystemTrayIcon, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

import agentlog as core
from agentlog import config
from .desktop_data import filter_exports, list_exports, load_settings, read_preview, save_settings
from .desktop_widgets import AgentDelegate, NumberItem, Table, TitleDelegate, icon, label, panel, stylesheet
from .sessions import collect_sessions

GUI_CFG = os.path.join(core.HERE, "agentlog_gui.json")


def vertical(widget, margins=(0, 0, 0, 0), spacing=0):
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def horizontal(widget=None, spacing=10):
    layout = QHBoxLayout(widget)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(spacing)
    return layout


def button(text, symbol=None, callback=None, primary=False, ghost=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setObjectName("Primary" if primary else "Ghost" if ghost else "")
    if symbol:
        widget.setIcon(icon(symbol, "#292132" if primary else "#b8afc6", 17))
        widget.setIconSize(QSize(17, 17))
    if callback:
        widget.clicked.connect(callback)
    return widget


class JobSignals(QObject):
    finished = pyqtSignal(object, object)


class Job(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work
        self.signals = JobSignals()

    def run(self):
        try:
            result = self.work()
        except Exception as exc:
            self.signals.finished.emit(None, str(exc))
        else:
            self.signals.finished.emit(result, None)


class Backdrop(QWidget):
    """A softly blurred wallpaper, painted beneath translucent Qt panels."""
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = dict(settings)
        self.pixmap = QPixmap()
        self.error = ""
        self.apply(settings)

    def apply(self, settings):
        self.settings = dict(settings)
        self.pixmap = QPixmap()
        self.error = ""
        path = settings.get("bg_image")
        if settings.get("bg_mode", "image" if path else "generated") == "image" and path:
            try:
                # Pillow is optional; Qt can display the image without blur too.
                from PIL import Image, ImageFilter, ImageOps
                from PIL.ImageQt import ImageQt
                with Image.open(path) as source:
                    source = ImageOps.exif_transpose(source).convert("RGBA")
                    source.thumbnail((1800, 1400))
                    blur = max(0, min(32, float(settings.get("bg_blur", 18))))
                    source = source.filter(ImageFilter.GaussianBlur(blur))
                    self.pixmap = QPixmap.fromImage(ImageQt(source))
            except ImportError:
                self.pixmap.load(path)
            except (OSError, ValueError) as exc:
                self.error = str(exc)
            if self.pixmap.isNull():
                self.error = self.error or "图片不存在或无法读取"
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        color = QColor(self.settings.get("bg_color", "#151417"))
        painter.fillRect(self.rect(), color if color.isValid() else QColor("#151417"))
        if not self.pixmap.isNull():
            contain = self.settings.get("bg_fit") == "contain"
            mode = Qt.AspectRatioMode.KeepAspectRatio if contain else Qt.AspectRatioMode.KeepAspectRatioByExpanding
            size = self.pixmap.size().scaled(self.size(), mode)
            rect = QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                          size.width(), size.height())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(rect, self.pixmap)
            dim = max(0, min(.9, float(self.settings.get("bg_dim", .60))))
            painter.fillRect(self.rect(), QColor(17, 15, 21, round((.32 + dim * .64) * 255)))
        painter.end()


class AppearanceDialog(QDialog):
    def __init__(self, settings, parent):
        super().__init__(parent)
        self.setWindowTitle("外观与背景")
        self.setMinimumWidth(580)
        self.settings = dict(settings)
        layout = vertical(self, (26, 24, 26, 24), 16)
        layout.addWidget(label("布置你的工作空间", "SectionTitle"))
        layout.addWidget(label("柔化背景，保留阅读的专注感。更改仅在应用后保存。", "Muted"))
        self.preview = Backdrop(self.settings)
        self.preview.setMinimumHeight(180)
        preview_layout = vertical(self.preview, (24, 24, 24, 24), 12)
        preview_layout.addWidget(label("对话资料库", "SectionTitle"))
        sample = panel()
        sample_layout = vertical(sample, (16, 12, 16, 12), 8)
        sample_layout.addWidget(label("项目讨论与实现记录"))
        sample_layout.addWidget(label("claude  ·  Markdown  ·  32 条消息", "Muted"))
        preview_layout.addWidget(sample)
        layout.addWidget(self.preview)
        choices = horizontal()
        choices.addWidget(button("选择图片", "folder", self.pick_image))
        choices.addWidget(button("纯色背景", callback=self.pick_color))
        choices.addWidget(button("恢复默认", callback=self.reset, ghost=True))
        choices.addStretch()
        layout.addLayout(choices)
        self.file_label = label("", "Muted", True)
        layout.addWidget(self.file_label)
        form = QFormLayout()
        form.setVerticalSpacing(18)
        self.dim = QSlider(Qt.Orientation.Horizontal)
        self.dim.setRange(0, 90)
        self.blur = QSlider(Qt.Orientation.Horizontal)
        self.blur.setRange(0, 32)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(72, 100)
        self.fit = QComboBox()
        self.fit.addItems(["填满窗口", "完整显示"])
        form.addRow("背景遮罩", self.dim)
        form.addRow("背景柔化", self.blur)
        form.addRow("面板浓度", self.opacity)
        form.addRow("图片适配", self.fit)
        layout.addLayout(form)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(100)
        self.debounce.timeout.connect(self.repaint_preview)
        for slider in (self.dim, self.blur, self.opacity):
            slider.valueChanged.connect(lambda: self.debounce.start())
        self.fit.currentIndexChanged.connect(lambda: self.debounce.start())
        actions = horizontal()
        actions.addStretch()
        actions.addWidget(button("取消", callback=self.reject, ghost=True))
        actions.addWidget(button("应用外观", callback=self.accept, primary=True))
        layout.addLayout(actions)
        self.load_controls()

    def load_controls(self):
        self.dim.setValue(round(float(self.settings.get("bg_dim", .6)) * 100))
        self.blur.setValue(round(float(self.settings.get("bg_blur", 18))))
        self.opacity.setValue(round(float(self.settings.get("panel_opacity", .94)) * 100))
        self.fit.setCurrentIndex(1 if self.settings.get("bg_fit") == "contain" else 0)
        self.repaint_preview()

    def repaint_preview(self):
        self.settings.update(bg_dim=self.dim.value() / 100, bg_blur=self.blur.value(),
                             panel_opacity=self.opacity.value() / 100,
                             bg_fit="contain" if self.fit.currentIndex() else "cover")
        self.preview.apply(self.settings)
        self.preview.setStyleSheet(stylesheet(self.settings["panel_opacity"]))
        path = self.settings.get("bg_image")
        self.file_label.setText(("无法读取图片，请重新选择。" if self.preview.error else Path(path).name)
                               if self.settings.get("bg_mode") == "image" and path else "中性深色背景")

    def pick_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择背景图片", "", "图片 (*.png *.jpg *.jpeg *.webp *.bmp)")
        if path:
            candidate = dict(self.settings, bg_mode="image", bg_image=path)
            self.preview.apply(candidate)
            if self.preview.error:
                QMessageBox.warning(self, "无法读取图片", "请选择有效的图片文件。")
                self.preview.apply(self.settings)
                return
            self.settings = candidate
            self.repaint_preview()

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.settings.get("bg_color", "#151417")), self)
        if color.isValid():
            self.settings.update(bg_color=color.name(), bg_mode="solid", bg_image="")
            self.repaint_preview()

    def reset(self):
        self.settings.update(bg_mode="generated", bg_image="", bg_color="#151417",
                             bg_dim=.6, bg_blur=18, panel_opacity=.94, bg_fit="cover")
        self.load_controls()

    def accept(self):
        self.debounce.stop()
        self.repaint_preview()
        super().accept()


class DesktopWindow(QMainWindow):
    def __init__(self, output_root=None, settings_path=None, autoload=True):
        super().__init__()
        self.output_root = str(output_root or core.OUTPUT_ROOT)
        self.settings_path = str(settings_path or GUI_CFG)
        self.settings = load_settings(self.settings_path)
        self.files, self.sessions = [], []
        self._count_cache = {}
        self.jobs = {}
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.current_page = 0
        self._quitting = False
        self.setWindowTitle("agentlog - 对话记录守护")
        self.resize(1380, 880)
        self.setMinimumSize(1080, 700)
        if os.path.isfile(core.ICON_PATH):
            from PyQt6.QtGui import QIcon
            self.setWindowIcon(QIcon(core.ICON_PATH))
        self.setStyleSheet(stylesheet(self.settings.get("panel_opacity", .94)))
        self.build()
        self.create_tray()
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(self.render_current)
        self.search.textChanged.connect(lambda: self.search_timer.start())
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self.focus_search)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.open_selected)
        self.status_timer = QTimer(self)
        self.status_timer.setInterval(4000)
        self.status_timer.timeout.connect(self.refresh_status)
        if autoload:
            QTimer.singleShot(0, self.refresh)
            self.status_timer.start()

    def build(self):
        root = QWidget()
        self.setCentralWidget(root)
        layout = horizontal(root, 0)
        sidebar = panel("Sidebar")
        sidebar.setFixedWidth(208)
        side = vertical(sidebar, (18, 28, 18, 20), 8)
        brand = horizontal(spacing=12)
        logo = label("")
        logo.setPixmap(icon("library", "#d0bcfa", 30).pixmap(30, 30))
        brand.addWidget(logo)
        brand.addWidget(label("agentlog", "Brand"))
        brand.addStretch()
        side.addLayout(brand)
        side.addWidget(label("  让每次对话，都有迹可循。", "Muted"))
        side.addSpacing(34)
        side.addWidget(label("  工作空间", "SectionLabel"))
        side.addSpacing(6)
        self.navigation = QButtonGroup(self)
        self.navigation.setExclusive(True)
        for i, (text, symbol) in enumerate((("对话资料库", "library"), ("会话记录", "sessions"),
                                          ("偏好设置", "settings"))):
            nav = button("  " + text, symbol, lambda checked=False, p=i: self.navigate(p))
            nav.setObjectName("Nav")
            nav.setCheckable(True)
            nav.setChecked(i == 0)
            self.navigation.addButton(nav, i)
            side.addWidget(nav)
        side.addSpacing(26)
        side.addWidget(label("  快捷访问", "SectionLabel"))
        side.addSpacing(6)
        side.addWidget(button("  导出文件夹", "folder", lambda: self.open_path(self.output_root), ghost=True))
        side.addStretch()
        service = panel("Service")
        service_layout = vertical(service, (14, 14, 14, 12), 10)
        service_head = horizontal()
        self.service_title = label("●  正在检查", "Muted")
        service_head.addWidget(self.service_title)
        service_head.addStretch()
        more = button("", "more", self.service_menu, ghost=True)
        more.setFixedWidth(30)
        more.setToolTip("守护服务控制")
        service_head.addWidget(more)
        service_layout.addLayout(service_head)
        self.service_note = label("自动记录 · 本地保存", "Muted", True)
        service_layout.addWidget(self.service_note)
        side.addWidget(service)
        side.addSpacing(8)
        side.addWidget(label("  AGENTLOG  /  LOCAL FIRST", "SectionLabel"))
        layout.addWidget(sidebar)
        self.backdrop = Backdrop(self.settings)
        layout.addWidget(self.backdrop, 1)
        main = vertical(self.backdrop, (30, 25, 30, 18), 18)
        self.breadcrumb = label("工作空间   /   对话资料库", "Muted")
        main.addWidget(self.breadcrumb)
        heading = horizontal(spacing=10)
        titles = vertical(None, spacing=7)
        self.page_title = label("对话资料库", "PageTitle")
        self.page_description = label("所有 Agent 的工作记录，汇集于此。", "Muted")
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_description)
        heading.addLayout(titles, 1)
        self.refresh_button = button("刷新", "refresh", self.refresh)
        self.scan_button = button("立即扫描", "scan", self.scan, primary=True)
        heading.addWidget(self.refresh_button)
        heading.addWidget(self.scan_button)
        main.addLayout(heading)
        self.metrics = QWidget()
        metrics = horizontal(self.metrics, 12)
        self.metric_values = []
        for title, symbol, value in (("归档文件", "library", "—"), ("接入 Agent", "agents", "—"),
                                     ("最近归档", "clock", "—")):
            card = panel("Stat")
            box = vertical(card, (18, 15, 18, 15), 8)
            row = horizontal()
            row.addWidget(label(title, "Muted"))
            row.addStretch()
            symbol_label = label("")
            symbol_label.setPixmap(icon(symbol, "#8e829f", 18).pixmap(18, 18))
            row.addWidget(symbol_label)
            box.addLayout(row)
            metric = label(value, "Metric")
            if symbol == "clock":
                metric.setStyleSheet("font-size: 21px;")
            box.addWidget(metric)
            self.metric_values.append(metric)
            metrics.addWidget(card, 1)
        main.addWidget(self.metrics)
        self.stack = QStackedWidget()
        main.addWidget(self.stack, 1)
        self.build_library()
        self.build_settings()
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(3)
        self.progress.hide()
        main.addWidget(self.progress)
        self.statusBar().setSizeGripEnabled(True)
        self.statusBar().showMessage("就绪，所有归档均保存在本地。")
        self.statusBar().addPermanentWidget(label("Ctrl+F 搜索    ·    F5 刷新", "Muted"))

    def build_library(self):
        page = QWidget()
        container = vertical(page, spacing=0)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(12)
        container.addWidget(splitter)
        content = panel()
        content.setMinimumWidth(530)
        box = vertical(content, (0, 0, 0, 0))
        filters = horizontal(spacing=9)
        filters.setContentsMargins(18, 16, 18, 16)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索文件名、项目或 Agent…")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setAccessibleName("搜索归档或会话")
        filters.addWidget(self.search, 1)
        self.agent_filter = QComboBox()
        self.agent_filter.setMinimumWidth(125)
        self.agent_filter.addItem("全部 Agent")
        self.agent_filter.currentTextChanged.connect(self.render_current)
        filters.addWidget(self.agent_filter)
        self.format_filter = QComboBox()
        self.format_filter.setMinimumWidth(104)
        self.format_filter.addItems(["全部格式", "MD", "TXT", "JSON"])
        self.format_filter.currentTextChanged.connect(self.render_current)
        filters.addWidget(self.format_filter)
        self.more_button = button("", "more", self.archive_menu, ghost=True)
        self.more_button.setFixedWidth(34)
        self.more_button.setToolTip("选择、思考内容筛选与清理")
        filters.addWidget(self.more_button)
        box.addLayout(filters)
        self.tables = QStackedWidget()
        self.file_table = Table(["对话文件", "Agent", "格式", "消息", "更新时间"])
        self.file_table.setItemDelegateForColumn(0, TitleDelegate(self.file_table))
        self.file_table.setItemDelegateForColumn(1, AgentDelegate(self.file_table))
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 108), (2, 72), (3, 68), (4, 155)):
            self.file_table.setColumnWidth(col, width)
        self.session_table = Table(["会话标题", "Agent", "消息", "最后更新"])
        self.session_table.setItemDelegateForColumn(0, TitleDelegate(self.session_table))
        self.session_table.setItemDelegateForColumn(1, AgentDelegate(self.session_table))
        self.session_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 108), (2, 68), (3, 155)):
            self.session_table.setColumnWidth(col, width)
        self.session_table.setSelectionMode(Table.SelectionMode.SingleSelection)
        for table in (self.file_table, self.session_table):
            table.itemSelectionChanged.connect(self.selection_changed)
            table.doubleClicked.connect(lambda _: self.open_selected())
            table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            table.customContextMenuRequested.connect(self.table_context_menu)
            self.tables.addWidget(table)
        box.addWidget(self.tables, 1)
        footer = horizontal()
        footer.setContentsMargins(18, 10, 18, 10)
        self.result_label = label("正在准备资料库…", "Muted")
        footer.addWidget(self.result_label)
        footer.addStretch()
        self.delete_button = button("删除选中", "trash", self.delete_selected, ghost=True)
        self.delete_button.setObjectName("Danger")
        self.delete_button.hide()
        footer.addWidget(self.delete_button)
        self.detail_toggle = button("详情", "info", self.toggle_detail, ghost=True)
        footer.addWidget(self.detail_toggle)
        box.addLayout(footer)
        splitter.addWidget(content)
        self.detail = panel("Detail")
        self.detail.setMinimumWidth(245)
        self.detail.setMaximumWidth(320)
        detail_box = vertical(self.detail, (20, 22, 20, 18), 15)
        detail_heading = horizontal()
        detail_heading.addWidget(label("归档详情", "SectionTitle"))
        detail_heading.addStretch()
        self.detail_badge = label("本地文件", "Muted")
        detail_heading.addWidget(self.detail_badge)
        detail_box.addLayout(detail_heading)
        self.detail_title = label("选择一份归档", "DetailTitle", True)
        self.detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_box.addWidget(self.detail_title)
        self.detail_meta = label("在左侧列表中选择文件，即可查看信息与内容预览。", "Muted", True)
        self.detail_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_box.addWidget(self.detail_meta)
        self.preview_label = label("内容预览", "SectionLabel")
        detail_box.addWidget(self.preview_label)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText("对话内容将在这里显示")
        self.preview.setMinimumHeight(100)
        detail_box.addWidget(self.preview, 1)
        self.open_button = button("打开完整文件", "open", self.open_selected, primary=True)
        self.open_button.setEnabled(False)
        detail_box.addWidget(self.open_button)
        detail_box.addWidget(button("打开所在文件夹", "folder", self.open_selected_folder, ghost=True))
        splitter.addWidget(self.detail)
        splitter.setSizes([800, 280])
        self.stack.addWidget(page)
        self.thinking_filter = "全部内容"
        self.session_loaded = False

    def build_settings(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        layout = vertical(inner, spacing=18)
        export = panel()
        box = vertical(export, (24, 22, 24, 24), 14)
        box.addWidget(label("归档偏好", "SectionTitle"))
        box.addWidget(label("用于手动扫描。后台守护进程沿用它启动时的配置。", "Muted", True))
        row = horizontal()
        row.addWidget(label("输出格式", "Muted"))
        row.addSpacing(30)
        self.formats = {}
        enabled = self.settings.get("output_formats", config.OUTPUT_FORMATS)
        for ext, title in (("md", "Markdown"), ("txt", "纯文本"), ("json", "JSON")):
            check = QCheckBox(title)
            check.setChecked(ext in enabled)
            check.toggled.connect(self.save_export_options)
            self.formats[ext] = check
            row.addWidget(check)
        row.addStretch()
        box.addLayout(row)
        self.thinking = QCheckBox("包含思考与推理内容")
        self.thinking.setChecked(bool(self.settings.get("include_thinking", config.INCLUDE_THINKING)))
        self.thinking.toggled.connect(self.save_export_options)
        box.addWidget(self.thinking)
        layout.addWidget(export)
        appearance = panel()
        box = vertical(appearance, (24, 22, 24, 22), 10)
        head = horizontal()
        head.addWidget(label("外观与背景", "SectionTitle"))
        head.addStretch()
        head.addWidget(button("自定义外观", "settings", self.appearance))
        box.addLayout(head)
        box.addWidget(label("中性深色界面 · 柔化壁纸 · 统一的阅读面板", "Muted"))
        layout.addWidget(appearance)
        service = panel()
        box = vertical(service, (24, 22, 24, 22), 14)
        box.addWidget(label("守护服务", "SectionTitle"))
        self.service_description = label("正在读取运行状态…", "Muted", True)
        box.addWidget(self.service_description)
        controls = horizontal()
        self.start_button = button("启动守护", "power", lambda: self.service_action("start"))
        self.stop_button = button("停止", callback=lambda: self.service_action("stop"))
        self.restart_button = button("重启", "refresh", lambda: self.service_action("restart"))
        for widget in (self.start_button, self.stop_button, self.restart_button):
            controls.addWidget(widget)
        controls.addStretch()
        box.addLayout(controls)
        self.autostart = QCheckBox("登录系统后自动启动守护服务")
        self.autostart.setChecked(self.autostart_enabled())
        self.autostart.toggled.connect(self.change_autostart)
        box.addWidget(self.autostart)
        layout.addWidget(service)
        storage = panel()
        box = vertical(storage, (24, 22, 24, 22), 12)
        row = horizontal()
        row.addWidget(label("本地存储", "SectionTitle"))
        row.addStretch()
        row.addWidget(button("打开目录", "folder", lambda: self.open_path(self.output_root)))
        box.addLayout(row)
        location = label(self.output_root, "Muted", True)
        location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(location)
        box.addWidget(label("所有归档均保留在本机。双击文件可在默认应用中阅读。", "Muted", True))
        layout.addWidget(storage)
        layout.addStretch()
        page.setWidget(inner)
        self.stack.addWidget(page)

    def navigate(self, page):
        self.current_page = page
        self.navigation.button(page).setChecked(True)
        titles = ("对话资料库", "会话记录", "偏好设置")
        descriptions = ("所有 Agent 的工作记录，汇集于此。", "按项目回顾对话，接续每一段工作。",
                        "调整归档方式，布置你的本地工作空间。")
        self.page_title.setText(titles[page])
        self.page_description.setText(descriptions[page])
        self.breadcrumb.setText("工作空间   /   " + titles[page])
        self.metrics.setVisible(page != 2)
        self.stack.setCurrentIndex(1 if page == 2 else 0)
        self.refresh_button.setVisible(page != 2)
        self.scan_button.setVisible(page != 2)
        if page != 2:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.tables.setCurrentIndex(page)
            self.format_filter.setVisible(page == 0)
            self.more_button.setVisible(page == 0)
            self.search.setPlaceholderText("搜索文件名、项目或 Agent…" if page == 0 else "搜索会话标题、项目或 Session ID…")
            if page == 1 and not self.session_loaded:
                self.load_sessions()
            self.update_agents()
            self.render_current()
        self.clear_detail()

    def focus_search(self):
        if self.current_page == 2:
            self.navigate(0)
        self.search.setFocus()
        self.search.selectAll()

    def run_job(self, name, work, done=None):
        if name in self.jobs:
            return False
        if name in ("scan", "prune", "service", "autostart") and self.backend_busy():
            return False
        job = Job(work)
        self.jobs[name] = job
        self.progress.setVisible(any(key != "status" for key in self.jobs))
        self.scan_button.setEnabled("scan" not in self.jobs)

        def complete(result, error):
            self.jobs.pop(name, None)
            self.progress.setVisible(any(key != "status" for key in self.jobs))
            self.scan_button.setEnabled("scan" not in self.jobs)
            self.scan_button.setText("正在归档…" if "scan" in self.jobs else "立即扫描")
            if name == "autostart":
                self.autostart.blockSignals(True)
                self.autostart.setChecked(self.autostart_enabled())
                self.autostart.blockSignals(False)
                self.autostart.setEnabled(True)
            if error:
                self.statusBar().showMessage(f"{name}失败：{error}")
                QMessageBox.warning(self, "操作未完成", error)
            elif done:
                done(result)

        job.signals.finished.connect(complete)
        self.pool.start(job)
        return True

    def backend_busy(self):
        busy = any(key in self.jobs for key in ("scan", "prune", "service", "autostart"))
        if busy:
            self.statusBar().showMessage("后台操作尚未完成，请稍候。您可以继续浏览归档。", 6000)
        return busy

    def refresh(self):
        self.statusBar().showMessage("正在刷新本地归档…")
        self.run_job("files", lambda: list_exports(self.output_root, self._count_cache), self.files_loaded)
        if self.current_page == 1:
            self.load_sessions()
        self.refresh_status()

    def files_loaded(self, files):
        self.files = files
        self.metric_values[0].setText(str(len(files)))
        self.metric_values[1].setText(str(len({item.agent for item in files})))
        self.metric_values[2].setText(datetime.fromtimestamp(max(item.modified for item in files)).strftime("%m / %d   %H:%M")
                                      if files else "暂无记录")
        if self.current_page == 0:
            self.update_agents()
            self.render_files()
        self.statusBar().showMessage(f"已更新 · {len(files)} 份本地归档", 8000)
        if self.backdrop.error:
            self.statusBar().showMessage("原背景图片无法读取，已显示默认背景。可在偏好设置中重新选择。")

    def load_sessions(self):
        self.session_table.show_empty("正在读取会话记录…\n您可以继续浏览归档文件。")
        self.run_job("sessions", collect_sessions, self.sessions_loaded)

    def sessions_loaded(self, result):
        self.sessions = result[0]
        self.session_loaded = True
        if self.current_page == 1:
            self.update_agents()
            self.render_sessions()

    def update_agents(self):
        current = self.agent_filter.currentText()
        agents = sorted({item.agent for item in self.files} if self.current_page == 0 else {row[0] for row in self.sessions})
        self.agent_filter.blockSignals(True)
        self.agent_filter.clear()
        self.agent_filter.addItems(["全部 Agent"] + agents)
        self.agent_filter.setCurrentText(current if current in agents else "全部 Agent")
        self.agent_filter.blockSignals(False)

    def render_current(self, *_):
        if self.current_page == 0:
            self.render_files()
        elif self.current_page == 1:
            self.render_sessions()

    def render_files(self):
        selected = {item.path for item in self.selected_files()}
        items = filter_exports(self.files, self.search.text(), self.agent_filter.currentText(),
                               self.format_filter.currentText(), self.thinking_filter)
        table = self.file_table
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(len(items))
        for row, item in enumerate(items):
            title = QTableWidgetItem(item.title)
            title.setData(Qt.ItemDataRole.UserRole, item)
            title.setData(Qt.ItemDataRole.UserRole + 1, "含思考内容  ·  " + item.name if item.thinking else item.name)
            title.setToolTip(item.path)
            table.setItem(row, 0, title)
            table.setItem(row, 1, QTableWidgetItem(item.agent))
            table.setItem(row, 2, QTableWidgetItem(item.extension.upper()))
            table.setItem(row, 3, NumberItem(item.messages, str(item.messages) if item.messages >= 0 else "—"))
            table.setItem(row, 4, NumberItem(item.modified, item.modified_text))
        table.setSortingEnabled(True)
        if not getattr(self, "_files_sorted", False):
            table.sortItems(4, Qt.SortOrder.DescendingOrder)
            self._files_sorted = True
        for row in range(table.rowCount()):
            if table.item(row, 0).data(Qt.ItemDataRole.UserRole).path in selected:
                from PyQt6.QtCore import QItemSelectionModel
                table.selectionModel().select(table.model().index(row, 0),
                    QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows)
        table.blockSignals(False)
        table.show_empty("没有找到匹配的归档\n换一个关键词，或点击「立即扫描」开始归档。")
        self.selection_changed()

    def render_sessions(self):
        query = self.search.text().strip().casefold()
        agent = self.agent_filter.currentText()
        rows = [row for row in self.sessions if (agent == "全部 Agent" or row[0] == agent)
                and (not query or any(query in str(row[i]).casefold() for i in (0, 1, 2, 3, 7)))]
        table = self.session_table
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            title = QTableWidgetItem(row[2] or "未命名会话")
            title.setData(Qt.ItemDataRole.UserRole, row)
            title.setData(Qt.ItemDataRole.UserRole + 1, row[1])
            title.setToolTip(row[1] + "\n" + row[7])
            table.setItem(i, 0, title)
            table.setItem(i, 1, QTableWidgetItem(row[0]))
            table.setItem(i, 2, NumberItem(row[6]))
            table.setItem(i, 3, QTableWidgetItem(row[5]))
        table.setSortingEnabled(True)
        if not getattr(self, "_sessions_sorted", False):
            table.sortItems(3, Qt.SortOrder.DescendingOrder)
            self._sessions_sorted = True
        table.blockSignals(False)
        table.show_empty("暂无匹配的会话\n试试其他项目名称或 Agent。" if self.session_loaded else "正在读取会话记录…")
        self.selection_changed()

    def selected_files(self):
        return [self.file_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in self.file_table.selectionModel().selectedRows()
                if self.file_table.item(index.row(), 0)]

    def selection_changed(self):
        if self.current_page == 2:
            return
        table = self.file_table if self.current_page == 0 else self.session_table
        rows = table.selectionModel().selectedRows()
        count = table.rowCount()
        self.result_label.setText(f"{count} 份归档" if self.current_page == 0 else f"{count} 个会话")
        self.delete_button.setVisible(self.current_page == 0 and bool(rows))
        if not rows:
            self.clear_detail()
            return
        self.result_label.setText(self.result_label.text() + f"  ·  已选 {len(rows)} 项")
        item = table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        if self.current_page == 0:
            self.detail_badge.setText(item.extension.upper())
            self.detail_title.setText(item.title)
            size = f"{item.size / 1024:.1f} KB" if item.size < 1024 * 1024 else f"{item.size / 1024 / 1024:.1f} MB"
            self.detail_meta.setText(f"Agent       {item.agent}\n消息数     {item.messages if item.messages >= 0 else '未知'}\n"
                                     f"文件大小  {size}\n更新时间  {item.modified_text}\n"
                                     f"思考内容  {'包含' if item.thinking else '不包含'}")
            self.preview.setPlainText(read_preview(item.path))
        else:
            self.detail_badge.setText(item[0])
            self.detail_title.setText(item[2] or "未命名会话")
            self.detail_meta.setText(f"消息数     {item[6]}\n开始时间  {item[4]}\n最后更新  {item[5]}\n\n项目\n{item[1]}")
            self.preview.setPlainText(f"Session ID\n{item[7]}\n\n项目路径\n{item[8]}")
        self.open_button.setEnabled(True)

    def clear_detail(self):
        self.detail_badge.setText("本地文件" if self.current_page != 1 else "会话记录")
        self.detail_title.setText("选择一份归档" if self.current_page != 1 else "选择一个会话")
        self.detail_meta.setText("选择列表中的记录，查看详细信息。\n双击可直接打开完整文件。")
        self.preview.clear()
        self.open_button.setEnabled(False)

    def toggle_detail(self):
        self.detail.setVisible(not self.detail.isVisible())

    def archive_menu(self):
        menu = QMenu(self)
        menu.addAction("全选当前文件", self.file_table.selectAll)
        menu.addAction("取消选择", self.file_table.clearSelection)
        submenu = menu.addMenu("思考内容筛选")
        for text in ("全部内容", "不含思考内容", "含思考内容"):
            action = submenu.addAction(text)
            action.setCheckable(True)
            action.setChecked(self.thinking_filter == text)
            action.triggered.connect(lambda checked=False, value=text: self.set_thinking_filter(value))
        menu.addSeparator()
        menu.addAction("清理小会话…", self.prune)
        menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))

    def set_thinking_filter(self, value):
        self.thinking_filter = value
        self.more_button.setToolTip("思考内容：" + value)
        self.render_files()

    def table_context_menu(self, point):
        table = self.file_table if self.current_page == 0 else self.session_table
        index = table.indexAt(point)
        if not index.isValid():
            return
        if not table.selectionModel().isRowSelected(index.row(), table.rootIndex()):
            table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction("打开完整文件", self.open_selected)
        menu.addAction("打开所在文件夹", self.open_selected_folder)
        if self.current_page == 0:
            menu.addSeparator()
            menu.addAction("删除选中文件…", self.delete_selected)
        menu.exec(table.viewport().mapToGlobal(point))

    def selected_path(self):
        if self.current_page == 0:
            files = self.selected_files()
            return files[0].path if files else None
        if self.current_page != 1:
            return None
        rows = self.session_table.selectionModel().selectedRows()
        if not rows:
            return None
        row = self.session_table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        tail = core.path_tail(row[8])
        sid = (row[7][4:] if row[7].startswith("ses_") else row[7])[:8]
        stems = {tail, tail + "-" + sid, tail + "-" + row[2]}
        match = next((item.path for item in self.files if item.agent.casefold() == row[0].casefold()
                      and Path(item.name).stem in stems), None)
        return match

    def open_selected(self):
        path = self.selected_path()
        if path:
            self.open_path(path)
        elif self.current_page == 1:
            self.statusBar().showMessage("尚未找到此会话的归档文件，请先扫描，或查看对应项目目录。", 8000)

    def open_selected_folder(self):
        path = self.selected_path()
        self.open_path(str(Path(path).parent) if path else self.output_root)

    def open_path(self, path):
        if not os.path.exists(path):
            self.statusBar().showMessage("文件或目录不存在，请刷新后重试。", 7000)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path))):
            QMessageBox.warning(self, "无法打开", "系统未能打开这个文件或目录。")

    def scan(self):
        if self.backend_busy():
            return
        formats = [ext for ext, check in self.formats.items() if check.isChecked()]
        if not formats:
            QMessageBox.information(self, "请选择输出格式", "请在偏好设置中至少保留一种输出格式。")
            return
        thinking = self.thinking.isChecked()
        self.statusBar().showMessage("正在扫描并归档，您可以继续浏览…")
        self.scan_button.setText("正在归档…")

        def work():
            changed = formats != config.OUTPUT_FORMATS or thinking != config.INCLUDE_THINKING
            config.set_options(formats=formats, include_thinking=thinking)
            state = core.load_state()
            if changed:
                state.clear()
            core.scan_once(state)
            core.save_state(state)

        def done(_):
            self.session_loaded = False
            self.refresh()
            self.statusBar().showMessage("扫描完成，本地归档已更新。", 8000)

        self.run_job("scan", work, done)

    def delete_selected(self):
        files = self.selected_files()
        if not files:
            return
        answer = QMessageBox.question(self, "删除归档文件",
            f"确定删除选中的 {len(files)} 份本地归档吗？\n源会话不会改动。此操作无法撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:
            return
        errors = []
        for item in files:
            try:
                os.remove(item.path)
            except OSError as exc:
                errors.append(str(exc))
        if errors:
            QMessageBox.warning(self, "部分文件未删除", "\n".join(errors[:3]))
        self.refresh()

    def prune(self):
        if self.backend_busy():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("清理小会话")
        layout = vertical(dialog, (24, 24, 24, 24), 18)
        layout.addWidget(label("清理长期闲置的小会话归档", "SectionTitle"))
        layout.addWidget(label("只删除符合条件的导出文件，源会话保留。清理后不会自动重新生成。", "Muted", True))
        form = QFormLayout()
        messages = QSpinBox()
        messages.setRange(0, 100000)
        messages.setValue(config.MIN_MESSAGES)
        hours = QDoubleSpinBox()
        hours.setRange(0, 100000)
        hours.setValue(config.PRUNE_AFTER_HOURS)
        form.addRow("消息数不超过", messages)
        form.addRow("已闲置（小时）", hours)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("查找可清理文件")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        options = dict(min_messages=messages.value(), hours=hours.value())

        def inspect():
            state = core.load_state()
            return core.prune_exports(state, dry_run=True, **options)

        def confirm(files):
            if not files:
                self.statusBar().showMessage("没有符合条件的小会话归档。", 8000)
                return
            names = "\n".join(Path(path).name for path in files[:6])
            if QMessageBox.question(self, "确认清理", f"将删除 {len(files)} 份归档，且不会自动重新生成。\n\n{names}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            def remove():
                state = core.load_state()
                removed = core.prune_exports(state, dry_run=False, **options)
                core.save_state(state)
                return removed
            self.run_job("prune", remove, lambda _: self.refresh())

        self.run_job("prune-preview", inspect, confirm)

    def save_export_options(self):
        if not hasattr(self, "thinking"):
            return
        formats = [ext for ext, check in self.formats.items() if check.isChecked()]
        if not formats:
            self.formats["md"].blockSignals(True)
            self.formats["md"].setChecked(True)
            self.formats["md"].blockSignals(False)
            formats = ["md"]
            self.statusBar().showMessage("至少保留一种输出格式，已保留 Markdown。", 6000)
        self.persist(output_formats=formats, include_thinking=self.thinking.isChecked())

    def persist(self, **changes):
        try:
            save_settings(self.settings_path, changes)
        except OSError as exc:
            QMessageBox.warning(self, "设置未能保存", str(exc))
            return False
        self.settings.update(changes)
        return True

    def appearance(self):
        dialog = AppearanceDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if self.persist(**dialog.settings):
                self.backdrop.apply(self.settings)
                self.setStyleSheet(stylesheet(self.settings.get("panel_opacity", .94)))

    @staticmethod
    def autostart_enabled():
        try:
            if os.name == "nt":
                return os.path.exists(core.startup_lnk_path()) and not core.autostart_blocked()
            return core._systemctl_user("is-enabled", "agentlog.service") == 0
        except Exception:
            return False

    def change_autostart(self, enabled):
        if self.backend_busy():
            self.autostart.blockSignals(True)
            self.autostart.setChecked(not enabled)
            self.autostart.blockSignals(False)
            return
        self.autostart.setEnabled(False)
        def done(_):
            self.autostart.blockSignals(True)
            self.autostart.setChecked(self.autostart_enabled())
            self.autostart.blockSignals(False)
            self.autostart.setEnabled(True)
            self.refresh_status()
        self.run_job("autostart", core.cmd_install if enabled else core.cmd_uninstall, done)

    def refresh_status(self):
        def work():
            pid = core.read_pid()
            running = core.is_running(pid)
            return pid, running, core.proxy_alive() if running else False
        self.run_job("status", work, self.status_loaded)

    def status_loaded(self, result):
        pid, running, proxy = result
        self.service_title.setText("●  守护运行中" if running else "○  守护已停止")
        self.service_title.setStyleSheet("color: #adc9b6;" if running else "color: #a69baa;")
        self.service_note.setText("代理连接正常 · 自动归档" if proxy else "代理未连接" if running else "启动后自动记录对话")
        self.service_description.setText(f"进程 {pid} · {'代理连接正常' if proxy else '代理未连接，请检查服务'}" if running else "服务已停止，手动扫描仍可使用。")
        self.start_button.setEnabled(not running)
        self.stop_button.setEnabled(running)
        self.restart_button.setEnabled(running)
        self._running = running

    def service_action(self, action):
        if self.backend_busy():
            return
        def work():
            if action in ("stop", "restart"):
                core.cmd_stop()
            if action in ("start", "restart"):
                core.cmd_start()
        self.run_job("service", work, lambda _: self.refresh_status())

    def service_menu(self):
        menu = QMenu(self)
        for title, action in (("启动守护", "start"), ("停止守护", "stop"), ("重启守护", "restart")):
            item = menu.addAction(title)
            item.triggered.connect(lambda checked=False, a=action: self.service_action(a))
        menu.addSeparator()
        menu.addAction("打开偏好设置", lambda: self.navigate(2))
        menu.exec(self.cursor().pos())

    def create_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon() if not self.windowIcon().isNull() else icon("library"), self)
        self.tray.setToolTip("agentlog · 本地对话归档")
        menu = QMenu(self)
        menu.addAction("打开 agentlog", self.restore)
        menu.addAction("立即扫描", self.scan)
        menu.addAction("导出目录", lambda: self.open_path(self.output_root))
        menu.addSeparator()
        menu.addAction("退出界面", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.restore() if reason in (
            QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        self.tray.show()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def quit_app(self):
        if self.jobs.keys() - {"status", "files", "sessions"}:
            self.statusBar().showMessage("操作尚未完成，请稍后退出；可先最小化窗口。", 6000)
            self.restore()
            return
        self._quitting = True
        self.status_timer.stop()
        if self.tray:
            self.tray.hide()
        self.pool.waitForDone()
        self.close()
        QApplication.instance().quit()

    def closeEvent(self, event):
        if self._quitting:
            event.accept()
        else:
            event.ignore()
            if self.tray:
                self.hide()
            else:
                self.showMinimized()


def run_desktop():
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("agentlog")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = DesktopWindow()
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(1380, screen.width() - 80), min(880, screen.height() - 70))
    window.show()
    if sys.platform == "win32":
        try:
            dark = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(int(window.winId()), 20,
                                                      ctypes.byref(dark), ctypes.sizeof(dark))
        except (OSError, AttributeError):
            pass
    return app.exec()
