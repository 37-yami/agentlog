"""The Qt desktop: a local archive workspace with asynchronous operations."""
import os
import sys
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Qt, pyqtSignal, QSize, QRect
from PyQt6.QtGui import QAction, QColor, QDesktopServices, QFont, QImage, QKeySequence, QPainter, QPalette, QPixmap, QShortcut
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QColorDialog, QComboBox, QDialog,
    QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox,
    QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider,
    QSpinBox, QSplitter, QStackedWidget, QSystemTrayIcon, QTableWidgetItem,
    QVBoxLayout, QWidget, QStatusBar, QGridLayout,
)

import agentlog as core
from agentlog import config
from .desktop_data import filter_exports, list_exports, load_settings, read_preview, save_settings
from .desktop_widgets import AgentDelegate, NumberItem, Table, TitleDelegate, icon, label, panel, stylesheet
from .sessions import collect_sessions
from .daily_view import DailyView
from .i18n import tr
from .appearance import PRESETS, contrast, make_tokens, normalize_settings, number, rgba, valid_color
from .window_chrome import TitleBar, create_resize_handles, position_resize_handles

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
        widget.setProperty("iconName", symbol)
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
            core.log("[gui-job] background operation failed", "ERROR", exc_info=True)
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
        self.sample = None
        self._render_key = None
        self.apply(settings)

    def apply(self, settings):
        self.settings = dict(settings)
        path = settings.get("bg_image")
        mode = settings.get("bg_mode", "image" if path else "generated")
        blur = number(settings.get("bg_blur"), 0, 0, 24)
        try:
            stamp = os.stat(path).st_mtime_ns if path and mode == "image" else None
        except (OSError, TypeError):
            stamp = None
        key = mode, path, stamp, blur
        if key == self._render_key:
            self.tokens = make_tokens(settings, self.sample)
            self.update()
            return
        self._render_key = key
        self.pixmap = QPixmap()
        self.error = ""
        self.sample = None
        if mode == "image" and path:
            try:
                # Pillow is optional; Qt can display the image without blur too.
                from PIL import Image, ImageFilter, ImageOps
                from PIL.ImageQt import ImageQt
                with Image.open(path) as source:
                    source = ImageOps.exif_transpose(source).convert("RGBA")
                    source.thumbnail((1800, 1400))
                    matte = Image.new("RGBA", source.size, "#b4b4b4")
                    self.sample = "#%02x%02x%02x" % Image.alpha_composite(matte, source).convert("RGB").resize((1, 1)).getpixel((0, 0))
                    source = source.filter(ImageFilter.GaussianBlur(blur))
                    self.pixmap = QPixmap.fromImage(ImageQt(source))
            except ImportError:
                self.pixmap.load(path)
                if not self.pixmap.isNull():
                    image = self.pixmap.toImage().scaled(16, 16)
                    colors = [image.pixelColor(x, y) for y in range(16) for x in range(16)]
                    self.sample = "#%02x%02x%02x" % tuple(round(sum(getattr(color, channel)() for color in colors) / 256)
                                                           for channel in ("red", "green", "blue"))
            except (OSError, ValueError, Image.DecompressionBombError) as exc:
                self.error = str(exc)
            if self.pixmap.isNull():
                self.error = self.error or tr('图片不存在或无法读取')
        self.tokens = make_tokens(settings, self.sample)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        color = QColor(self.settings.get("bg_color", "#24252b"))
        if not self.pixmap.isNull():
            color = QColor(self.tokens["surface"])
        painter.fillRect(self.rect(), color if color.isValid() else QColor("#24252b"))
        if not self.pixmap.isNull():
            contain = self.settings.get("bg_fit") == "contain"
            mode = Qt.AspectRatioMode.KeepAspectRatio if contain else Qt.AspectRatioMode.KeepAspectRatioByExpanding
            size = self.pixmap.size().scaled(self.size(), mode)
            rect = QRect((self.width() - size.width()) // 2, (self.height() - size.height()) // 2,
                          size.width(), size.height())
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            painter.drawPixmap(rect, self.pixmap)
        if self.tokens["veil"] > 0:
            overlay = QColor(self.tokens["surface"])
            overlay.setAlpha(round(self.tokens["veil"] * 255))
            painter.fillRect(self.rect(), overlay)
        painter.end()


class AppearanceDialog(QDialog):
    def __init__(self, settings, parent):
        super().__init__(parent)
        self.setWindowTitle(tr('外观与背景'))
        self.settings = normalize_settings(settings)
        self.setMinimumWidth(640)
        outer = vertical(self, spacing=0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        layout = vertical(body, (26, 24, 26, 18), 12)
        layout.addWidget(label(tr('让图片与内容自然共存'), "SectionTitle"))
        layout.addWidget(label(tr('背景贯穿整窗，文字和面板随明暗模式一起变化。'), "Muted"))
        self.preview = Backdrop(self.settings)
        self.preview.setMinimumHeight(150)
        preview_layout = vertical(self.preview, (18, 16, 18, 16), 10)
        preview_layout.addWidget(label(tr('agentlog  ·  工作空间'), "SectionTitle"))
        sample = panel()
        sample_layout = vertical(sample, (14, 12, 14, 12), 7)
        sample_layout.addWidget(label(tr('项目讨论与实现记录')))
        sample_layout.addWidget(label(tr('claude  ·  Markdown  ·  32 条消息'), "Muted"))
        preview_layout.addWidget(sample)
        layout.addWidget(self.preview)
        choices = horizontal()
        choices.addWidget(button(tr('选择背景图片'), "folder", self.pick_image))
        choices.addWidget(button(tr('自定义颜色'), callback=self.pick_color))
        choices.addWidget(button(tr('恢复默认'), callback=self.reset, ghost=True))
        choices.addStretch()
        layout.addLayout(choices)
        self.file_label = label("", "Muted", True)
        layout.addWidget(self.file_label)
        layout.addWidget(label(tr('常用纯色'), "SectionLabel"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self.swatches = []
        for i, (name, color) in enumerate(PRESETS):
            swatch = self.color_button(name, color)
            self.swatches.append(swatch)
            grid.addWidget(swatch, i // 4, i % 4)
        layout.addLayout(grid)
        self.favorites_box = QWidget()
        self.favorites_layout = vertical(self.favorites_box, spacing=6)
        layout.addWidget(self.favorites_box)
        self.render_favorites()
        form = QFormLayout()
        form.setVerticalSpacing(13)
        self.scheme = QComboBox()
        self.scheme.addItem(tr('自动 · 跟随图片 / 纯色背景'), "auto")
        self.scheme.addItem(tr('浅色 · 深色文字'), "light")
        self.scheme.addItem(tr('深色 · 浅色文字'), "dark")
        form.addRow(tr('明暗模式'), self.scheme)
        self.dim = QSlider(Qt.Orientation.Horizontal)
        self.dim.setRange(0, 80)
        self.blur = QSlider(Qt.Orientation.Horizontal)
        self.blur.setRange(0, 24)
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(8, 100)
        for title, slider, suffix in ((tr('背景遮罩'), self.dim, "%"), (tr('图片模糊'), self.blur, " px"),
                                       (tr('面板浓度'), self.opacity, "%")):
            row = QWidget()
            line = horizontal(row)
            line.addWidget(slider, 1)
            value_label = label("", "Muted")
            value_label.setMinimumWidth(48)
            value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            slider.valueChanged.connect(lambda value, target=value_label, unit=suffix: target.setText(str(value) + unit))
            line.addWidget(value_label)
            value_label.setText(str(slider.value()) + suffix)
            form.addRow(title, row)
        self.fit = QComboBox()
        self.fit.addItems([tr('填满窗口'), tr('完整显示')])
        form.addRow(tr('图片适配'), self.fit)
        layout.addLayout(form)
        self.scheme_note = label("", "Muted", True)
        layout.addWidget(self.scheme_note)
        layout.addWidget(label(tr('低模糊保留图片细节；画面复杂时，可适当提高面板浓度。\n自定义颜色会加入收藏，点击应用后随设置保存。'), "Muted", True))
        scroll.setWidget(body)
        outer.addWidget(scroll, 1)
        actions = horizontal()
        actions.setContentsMargins(26, 14, 26, 18)
        actions.addStretch()
        actions.addWidget(button(tr('取消'), callback=self.reject, ghost=True))
        actions.addWidget(button(tr('应用外观'), callback=self.accept, primary=True))
        outer.addLayout(actions)
        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(90)
        self.debounce.timeout.connect(self.repaint_preview)
        for slider in (self.dim, self.blur, self.opacity):
            slider.valueChanged.connect(lambda: self.debounce.start())
        self.fit.currentIndexChanged.connect(lambda: self.debounce.start())
        self.scheme.currentIndexChanged.connect(lambda: self.debounce.start())
        self.load_controls()
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(680, min(820, available.height() - 65))

    def color_button(self, name, color, favorite=False):
        swatch = button(name, callback=lambda: self.pick_preset(color))
        swatch.setObjectName("Swatch")
        swatch.setProperty("swatchColor", color)
        swatch.setCheckable(True)
        foreground = make_tokens({"bg_color": color})["text"]
        swatch.setStyleSheet(f"QPushButton {{background: {color}; color: {foreground}; border: 1px solid rgba(128,128,128,90);}} "
                            "QPushButton:checked {border: 2px solid #9c7ccf;} QPushButton:hover {border: 2px solid #9c7ccf;}")
        swatch.setToolTip(color + (tr(' · 右键移除收藏') if favorite else ""))
        if favorite:
            swatch.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            def menu(point):
                popup = QMenu(swatch)
                popup.addAction(tr('移除这个收藏色'), lambda: self.remove_favorite(color))
                popup.exec(swatch.mapToGlobal(point))
            swatch.customContextMenuRequested.connect(menu)
        return swatch

    def render_favorites(self):
        while self.favorites_layout.count():
            item = self.favorites_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        favorites = self.settings.get("favorite_colors", [])
        self.favorites_box.setVisible(bool(favorites))
        if not favorites:
            return
        self.favorites_layout.addWidget(label(tr('我的收藏色 · 右键移除'), "SectionLabel"))
        holder = QWidget()
        grid = QGridLayout(holder)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(7)
        for i, color in enumerate(favorites):
            grid.addWidget(self.color_button(color, color, True), i // 4, i % 4)
        self.favorites_layout.addWidget(holder)

    def remove_favorite(self, color):
        self.settings["favorite_colors"] = [item for item in self.settings["favorite_colors"] if item != color]
        self.render_favorites()

    def pick_preset(self, color):
        self.settings.update(bg_color=color, bg_mode="solid", bg_image="")
        self.repaint_preview()

    def load_controls(self):
        self.dim.setValue(round(self.settings["bg_dim"] * 100))
        self.blur.setValue(round(self.settings["bg_blur"]))
        self.opacity.setValue(round(self.settings["panel_opacity"] * 100))
        self.fit.setCurrentIndex(1 if self.settings.get("bg_fit") == "contain" else 0)
        self.scheme.setCurrentIndex(max(0, self.scheme.findData(self.settings.get("color_scheme", "auto"))))
        self.repaint_preview()

    def repaint_preview(self):
        self.settings.update(bg_dim=self.dim.value() / 100, bg_blur=self.blur.value(),
                             panel_opacity=self.opacity.value() / 100,
                             bg_fit="contain" if self.fit.currentIndex() else "cover",
                             color_scheme=self.scheme.currentData())
        self.preview.apply(self.settings)
        tokens = self.preview.tokens
        self.setProperty("appearanceTokens", tokens)
        self.setStyleSheet(stylesheet(self.settings["panel_opacity"], tokens))
        self.scheme_note.setText((tr('自动选择：') if self.settings["color_scheme"] == "auto" else tr('当前模式：'))
                                 + (tr('深色模式 · 浅色文字') if tokens["dark"] else tr('浅色模式 · 深色文字')))
        for swatch in self.findChildren(QPushButton):
            color = swatch.property("swatchColor")
            if color:
                swatch.setChecked(self.settings.get("bg_mode") == "solid" and color == self.settings.get("bg_color"))
            symbol = swatch.property("iconName")
            if symbol:
                swatch.setIcon(icon(symbol, tokens["icon"], 17))
        path = self.settings.get("bg_image")
        self.file_label.setText((tr('无法读取图片，请重新选择。') if self.preview.error else Path(path).name)
                               if self.settings.get("bg_mode") == "image" and path else tr('纯色背景 · 可直接选择下方预设'))

    def pick_image(self):
        path, _ = QFileDialog.getOpenFileName(self, tr('选择背景图片'), "", tr('图片 (*.png *.jpg *.jpeg *.webp *.bmp)'))
        if path:
            candidate = dict(self.settings, bg_mode="image", bg_image=path)
            self.preview.apply(candidate)
            if self.preview.error:
                QMessageBox.warning(self, tr('无法读取图片'), tr('请选择有效的图片文件。'))
                self.preview.apply(self.settings)
                return
            self.settings = candidate
            self.repaint_preview()

    def pick_color(self):
        color = QColorDialog.getColor(QColor(self.settings.get("bg_color", "#24252b")), self)
        if color.isValid():
            value = color.name()
            favorites = self.settings.get("favorite_colors", [])
            self.settings["favorite_colors"] = list(dict.fromkeys([value] + favorites))[:12]
            self.render_favorites()
            self.pick_preset(value)

    def reset(self):
        self.settings.update(bg_mode="solid", bg_image="", bg_color="#24252b", color_scheme="auto",
                             bg_dim=.12, bg_blur=0, panel_opacity=.28, bg_fit="cover")
        self.load_controls()

    def accept(self):
        self.debounce.stop()
        self.repaint_preview()
        super().accept()

    def reject(self):
        self.debounce.stop()
        super().reject()


class DesktopWindow(QMainWindow):
    def __init__(self, output_root=None, settings_path=None, autoload=True):
        super().__init__()
        self.output_root = str(output_root or core.OUTPUT_ROOT)
        self.settings_path = str(settings_path or GUI_CFG)
        self.settings = normalize_settings(load_settings(self.settings_path))
        self.tokens = make_tokens(self.settings)
        self.files, self.sessions = [], []
        self._count_cache = {}
        self.jobs = {}
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(3)
        self.current_page = 0
        self._quitting = False
        self.setWindowTitle(tr('agentlog - 对话记录守护'))
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.resize(1380, 880)
        self.setMinimumSize(1080, 700)
        if os.path.isfile(core.ICON_PATH):
            from PyQt6.QtGui import QIcon
            self.setWindowIcon(QIcon(core.ICON_PATH))
        self.setStyleSheet(stylesheet(self.settings["panel_opacity"], self.tokens))
        self.build()
        self.resize_handles = create_resize_handles(self)
        self.apply_appearance(self.settings)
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
        root = Backdrop(self.settings)
        self.backdrop = root
        self.setCentralWidget(root)
        outer = vertical(root)
        self.title_bar = TitleBar(self)
        outer.addWidget(self.title_bar)
        body = QWidget()
        outer.addWidget(body, 1)
        layout = horizontal(body, 0)
        sidebar = panel("Sidebar")
        sidebar.setFixedWidth(208)
        side = vertical(sidebar, (18, 28, 18, 20), 8)
        brand = horizontal(spacing=12)
        logo = label("")
        logo.setProperty("iconName", "library")
        logo.setProperty("iconSize", 30)
        logo.setPixmap(icon("library", "#d0bcfa", 30).pixmap(30, 30))
        brand.addWidget(logo)
        brand.addWidget(label("agentlog", "Brand"))
        brand.addStretch()
        side.addLayout(brand)
        side.addWidget(label(tr('  让每次对话，都有迹可循。'), "Muted"))
        side.addSpacing(34)
        side.addWidget(label(tr('  工作空间'), "SectionLabel"))
        side.addSpacing(6)
        self.navigation = QButtonGroup(self)
        self.navigation.setExclusive(True)
        for i, text, symbol in ((0, tr('对话资料库'), "library"), (3, tr('每日对话'), "clock"),
                                (1, tr('会话记录'), "sessions"), (2, tr('偏好设置'), "settings")):
            nav = button("  " + text, symbol, lambda checked=False, p=i: self.navigate(p))
            nav.setObjectName("Nav")
            nav.setCheckable(True)
            nav.setChecked(i == 0)
            self.navigation.addButton(nav, i)
            side.addWidget(nav)
        side.addSpacing(26)
        side.addWidget(label(tr('  快捷访问'), "SectionLabel"))
        side.addSpacing(6)
        side.addWidget(button(tr('  导出文件夹'), "folder", lambda: self.open_path(self.output_root), ghost=True))
        side.addStretch()
        service = panel("Service")
        service_layout = vertical(service, (14, 14, 14, 12), 10)
        service_head = horizontal()
        self.service_title = label(tr('●  正在检查'), "Muted")
        service_head.addWidget(self.service_title)
        service_head.addStretch()
        more = button("", "more", self.service_menu, ghost=True)
        more.setFixedWidth(30)
        more.setToolTip(tr('守护服务控制'))
        service_head.addWidget(more)
        service_layout.addLayout(service_head)
        self.service_note = label(tr('自动记录 · 本地保存'), "Muted", True)
        service_layout.addWidget(self.service_note)
        side.addWidget(service)
        side.addSpacing(8)
        side.addWidget(label("  AGENTLOG  /  LOCAL FIRST", "SectionLabel"))
        layout.addWidget(sidebar)
        self.workspace = QWidget()
        layout.addWidget(self.workspace, 1)
        main = vertical(self.workspace, (30, 22, 30, 16), 16)
        self.breadcrumb = label(tr('工作空间   /   对话资料库'), "Muted")
        main.addWidget(self.breadcrumb)
        heading = horizontal(spacing=10)
        titles = vertical(None, spacing=7)
        self.page_title = label(tr('对话资料库'), "PageTitle")
        self.page_description = label(tr('所有 Agent 的工作记录，汇集于此。'), "Muted")
        titles.addWidget(self.page_title)
        titles.addWidget(self.page_description)
        heading.addLayout(titles, 1)
        self.refresh_button = button(tr('刷新'), "refresh", self.refresh)
        self.scan_button = button(tr('立即扫描'), "scan", self.scan, primary=True)
        heading.addWidget(self.refresh_button)
        heading.addWidget(self.scan_button)
        main.addLayout(heading)
        self.metrics = QWidget()
        metrics = horizontal(self.metrics, 12)
        self.metric_values = []
        for title, symbol, value in ((tr('归档文件'), "library", "—"), (tr('接入 Agent'), "agents", "—"),
                                     (tr('最近归档'), "clock", "—")):
            card = panel("Stat")
            box = vertical(card, (18, 15, 18, 15), 8)
            row = horizontal()
            row.addWidget(label(title, "Muted"))
            row.addStretch()
            symbol_label = label("")
            symbol_label.setProperty("iconName", symbol)
            symbol_label.setProperty("iconSize", 18)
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
        self.daily_page = DailyView(self)
        self.stack.addWidget(self.daily_page)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.setFixedHeight(3)
        self.progress.hide()
        main.addWidget(self.progress)
        self._status_bar = QStatusBar(root)
        outer.addWidget(self._status_bar)
        self.statusBar().setSizeGripEnabled(True)
        self.statusBar().showMessage(tr('就绪，所有归档均保存在本地。'))
        self.statusBar().addPermanentWidget(label(tr('Ctrl+F 搜索    ·    F5 刷新'), "Muted"))

    def statusBar(self):
        return self._status_bar if hasattr(self, "_status_bar") else super().statusBar()

    def apply_appearance(self, settings):
        self.settings = normalize_settings(settings)
        self.backdrop.apply(self.settings)
        self.tokens = self.backdrop.tokens
        self.setProperty("appearanceTokens", self.tokens)
        palette = self.palette()
        for role in (QPalette.ColorRole.WindowText, QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText):
            palette.setColor(role, QColor(self.tokens["text"]))
        palette.setColor(QPalette.ColorRole.Base, Qt.GlobalColor.transparent)
        palette.setColor(QPalette.ColorRole.Window, QColor(self.tokens["surface"]))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(self.tokens["selection"]))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(self.tokens["text"]))
        self.setPalette(palette)
        self.setStyleSheet(stylesheet(self.settings["panel_opacity"], self.tokens))
        self.refresh_icons()
        if hasattr(self, "_running"):
            self.service_title.setStyleSheet("color: " + self.tokens["positive" if self._running else "muted"] + ";")
        self.file_table.viewport().update()
        self.session_table.viewport().update()
        self.update()

    def refresh_icons(self):
        for widget in self.findChildren(QPushButton):
            symbol = widget.property("iconName")
            if symbol:
                foreground = self.tokens["on_accent"] if widget.objectName() == "Primary" else self.tokens["icon"]
                widget.setIcon(icon(symbol, foreground, widget.iconSize().width()))
        for widget in self.findChildren(QLabel):
            symbol = widget.property("iconName")
            if symbol:
                size = widget.property("iconSize") or 18
                widget.setPixmap(icon(symbol, self.tokens["accent"], size).pixmap(size, size))
        if hasattr(self, "search_icon"):
            self.search_icon.setIcon(icon("search", self.tokens["icon"]))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "resize_handles"):
            position_resize_handles(self, self.resize_handles)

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
        self.search.setPlaceholderText(tr('搜索文件名、项目或 Agent…'))
        self.search.setClearButtonEnabled(True)
        self.search_icon = self.search.addAction(icon("search"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setAccessibleName(tr('搜索归档或会话'))
        filters.addWidget(self.search, 1)
        self.agent_filter = QComboBox()
        self.agent_filter.setMinimumWidth(125)
        self.agent_filter.addItem(tr('全部 Agent'))
        self.agent_filter.currentTextChanged.connect(self.render_current)
        filters.addWidget(self.agent_filter)
        self.format_filter = QComboBox()
        self.format_filter.setMinimumWidth(104)
        self.format_filter.addItems([tr('全部格式'), "MD", "TXT", "JSON"])
        self.format_filter.currentTextChanged.connect(self.render_current)
        filters.addWidget(self.format_filter)
        self.more_button = button("", "more", self.archive_menu, ghost=True)
        self.more_button.setFixedWidth(34)
        self.more_button.setToolTip(tr('选择、思考内容筛选与清理'))
        filters.addWidget(self.more_button)
        box.addLayout(filters)
        self.tables = QStackedWidget()
        self.file_table = Table([tr('对话文件'), "Agent", tr('格式'), tr('消息'), tr('更新时间')])
        self.file_table.setItemDelegateForColumn(0, TitleDelegate(self.file_table))
        self.file_table.setItemDelegateForColumn(1, AgentDelegate(self.file_table))
        self.file_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 168), (2, 72), (3, 68), (4, 155)):
            self.file_table.setColumnWidth(col, width)
        self.session_table = Table([tr('会话标题'), "Agent", tr('消息'), tr('最后更新')])
        self.session_table.setItemDelegateForColumn(0, TitleDelegate(self.session_table))
        self.session_table.setItemDelegateForColumn(1, AgentDelegate(self.session_table))
        self.session_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for col, width in ((1, 168), (2, 68), (3, 155)):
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
        self.result_label = label(tr('正在准备资料库…'), "Muted")
        footer.addWidget(self.result_label)
        footer.addStretch()
        self.delete_button = button(tr('删除选中'), "trash", self.delete_selected, ghost=True)
        self.delete_button.setObjectName("Danger")
        self.delete_button.hide()
        footer.addWidget(self.delete_button)
        self.detail_toggle = button(tr('详情'), "info", self.toggle_detail, ghost=True)
        footer.addWidget(self.detail_toggle)
        box.addLayout(footer)
        splitter.addWidget(content)
        self.detail = panel("Detail")
        self.detail.setMinimumWidth(245)
        self.detail.setMaximumWidth(320)
        detail_box = vertical(self.detail, (20, 22, 20, 18), 15)
        detail_heading = horizontal()
        detail_heading.addWidget(label(tr('归档详情'), "SectionTitle"))
        detail_heading.addStretch()
        self.detail_badge = label(tr('本地文件'), "Muted")
        detail_heading.addWidget(self.detail_badge)
        detail_box.addLayout(detail_heading)
        self.detail_title = label(tr('选择一份归档'), "DetailTitle", True)
        self.detail_title.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_box.addWidget(self.detail_title)
        self.detail_meta = label(tr('在左侧列表中选择文件，即可查看信息与内容预览。'), "Muted", True)
        self.detail_meta.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        detail_box.addWidget(self.detail_meta)
        self.preview_label = label(tr('内容预览'), "SectionLabel")
        detail_box.addWidget(self.preview_label)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setPlaceholderText(tr('对话内容将在这里显示'))
        self.preview.setMinimumHeight(100)
        detail_box.addWidget(self.preview, 1)
        self.open_button = button(tr('打开完整文件'), "open", self.open_selected, primary=True)
        self.open_button.setEnabled(False)
        detail_box.addWidget(self.open_button)
        detail_box.addWidget(button(tr('打开所在文件夹'), "folder", self.open_selected_folder, ghost=True))
        splitter.addWidget(self.detail)
        splitter.setSizes([800, 280])
        self.stack.addWidget(page)
        self.thinking_filter = tr('全部内容')
        self.session_loaded = False

    def build_settings(self):
        page = QScrollArea()
        page.setWidgetResizable(True)
        inner = QWidget()
        inner.setStyleSheet("background: transparent;")
        layout = vertical(inner, spacing=18)
        export = panel()
        box = vertical(export, (24, 22, 24, 24), 14)
        box.addWidget(label(tr('归档偏好'), "SectionTitle"))
        box.addWidget(label(tr('用于手动扫描。后台守护进程沿用它启动时的配置。'), "Muted", True))
        row = horizontal()
        row.addWidget(label(tr('输出格式'), "Muted"))
        row.addSpacing(30)
        self.formats = {}
        enabled = self.settings.get("output_formats", config.OUTPUT_FORMATS)
        for ext, title in (("md", "Markdown"), ("txt", tr('纯文本')), ("json", "JSON")):
            check = QCheckBox(title)
            check.setChecked(ext in enabled)
            check.toggled.connect(self.save_export_options)
            self.formats[ext] = check
            row.addWidget(check)
        row.addStretch()
        box.addLayout(row)
        self.thinking = QCheckBox(tr('包含思考与推理内容'))
        self.thinking.setChecked(bool(self.settings.get("include_thinking", config.INCLUDE_THINKING)))
        self.thinking.toggled.connect(self.save_export_options)
        box.addWidget(self.thinking)
        # interface language (applies after restarting the UI)
        lang_row = horizontal()
        lang_row.addWidget(label(tr('界面语言'), "Muted"))
        lang_row.addSpacing(30)
        self.lang_combo = QComboBox()
        from . import i18n
        self.lang_combo.addItem(tr('中文'), "zh")
        self.lang_combo.addItem(tr('English'), "en")
        current = self.lang_combo.findData(i18n.LANG)
        self.lang_combo.setCurrentIndex(max(0, current))
        self.lang_combo.currentIndexChanged.connect(self.change_language)
        lang_row.addWidget(self.lang_combo)
        lang_row.addWidget(label(tr('切换后重启界面生效。'), "Muted", True))
        lang_row.addStretch()
        box.addLayout(lang_row)
        layout.addWidget(export)
        appearance = panel()
        box = vertical(appearance, (24, 22, 24, 22), 10)
        head = horizontal()
        head.addWidget(label(tr('外观与背景'), "SectionTitle"))
        head.addStretch()
        head.addWidget(button(tr('自定义外观'), "settings", self.appearance))
        box.addLayout(head)
        box.addWidget(label(tr('整窗背景 · 通透面板 · 自动 / 浅色 / 深色模式 · 常用纯色与收藏'), "Muted", True))
        layout.addWidget(appearance)
        service = panel()
        box = vertical(service, (24, 22, 24, 22), 14)
        box.addWidget(label(tr('守护服务'), "SectionTitle"))
        self.service_description = label(tr('正在读取运行状态…'), "Muted", True)
        box.addWidget(self.service_description)
        controls = horizontal()
        self.start_button = button(tr('启动守护'), "power", lambda: self.service_action("start"))
        self.stop_button = button(tr('停止'), callback=lambda: self.service_action("stop"))
        self.restart_button = button(tr('重启'), "refresh", lambda: self.service_action("restart"))
        for widget in (self.start_button, self.stop_button, self.restart_button):
            controls.addWidget(widget)
        controls.addStretch()
        box.addLayout(controls)
        self.autostart = QCheckBox(tr('登录系统后自动启动守护服务'))
        self.autostart.setChecked(self.autostart_enabled())
        self.autostart.toggled.connect(self.change_autostart)
        box.addWidget(self.autostart)
        layout.addWidget(service)
        storage = panel()
        box = vertical(storage, (24, 22, 24, 22), 12)
        row = horizontal()
        row.addWidget(label(tr('本地存储'), "SectionTitle"))
        row.addStretch()
        row.addWidget(button(tr('打开目录'), "folder", lambda: self.open_path(self.output_root)))
        box.addLayout(row)
        location = label(self.output_root, "Muted", True)
        location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(location)
        box.addWidget(label(tr('所有归档均保留在本机。双击文件可在默认应用中阅读。'), "Muted", True))
        layout.addWidget(storage)
        layout.addStretch()
        page.setWidget(inner)
        self.stack.addWidget(page)

    def navigate(self, page):
        self.current_page = page
        self.navigation.button(page).setChecked(True)
        titles = (tr('对话资料库'), tr('会话记录'), tr('偏好设置'), tr('每日对话'))
        descriptions = (tr('所有 Agent 的工作记录，汇集于此。'), tr('按项目回顾对话，接续每一段工作。'),
                        tr('调整归档方式，布置你的本地工作空间。'), tr('选择日期，回顾当天与各个 Agent 的对话。'))
        self.page_title.setText(titles[page])
        self.page_description.setText(descriptions[page])
        self.breadcrumb.setText(tr('工作空间   /   ') + titles[page])
        self.metrics.setVisible(page in (0, 1))
        self.stack.setCurrentIndex(2 if page == 3 else 1 if page == 2 else 0)
        self.refresh_button.setVisible(page != 2)
        self.scan_button.setVisible(page != 2)
        if page == 3:
            if not self.daily_page.loaded:
                self.daily_page.reload()
        elif page != 2:
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
            self.tables.setCurrentIndex(page)
            self.format_filter.setVisible(page == 0)
            self.more_button.setVisible(page == 0)
            self.search.setPlaceholderText(tr('搜索文件名、项目或 Agent…') if page == 0 else tr('搜索会话标题、项目或 Session ID…'))
            if page == 1 and not self.session_loaded:
                self.load_sessions()
            self.update_agents()
            self.render_current()
        self.clear_detail()

    def focus_search(self):
        if self.current_page == 3:
            self.daily_page.search.setFocus()
            self.daily_page.search.selectAll()
            return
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
            self.scan_button.setText(tr('正在归档…') if "scan" in self.jobs else tr('立即扫描'))
            if name == "autostart":
                self.autostart.blockSignals(True)
                self.autostart.setChecked(self.autostart_enabled())
                self.autostart.blockSignals(False)
                self.autostart.setEnabled(True)
            if error:
                self.statusBar().showMessage(f"{name}{tr('失败：')}{error}")
                QMessageBox.warning(self, tr('操作未完成'), error)
            elif done:
                done(result)

        job.signals.finished.connect(complete)
        self.pool.start(job)
        return True

    def backend_busy(self):
        busy = any(key in self.jobs for key in ("scan", "prune", "service", "autostart"))
        if busy:
            self.statusBar().showMessage(tr('后台操作尚未完成，请稍候。您可以继续浏览归档。'), 6000)
        return busy

    def refresh(self):
        if self.current_page == 3:
            self.daily_page.reload()
            self.refresh_status()
            return
        self.statusBar().showMessage(tr('正在刷新本地归档…'))
        self.run_job("files", lambda: list_exports(self.output_root, self._count_cache), self.files_loaded)
        if self.current_page == 1:
            self.load_sessions()
        self.refresh_status()

    def files_loaded(self, files):
        self.files = files
        self.metric_values[0].setText(str(len(files)))
        self.metric_values[1].setText(str(len({item.agent for item in files})))
        self.metric_values[2].setText(datetime.fromtimestamp(max(item.modified for item in files)).strftime("%m / %d   %H:%M")
                                      if files else tr('暂无记录'))
        if self.current_page == 0:
            self.update_agents()
            self.render_files()
        self.statusBar().showMessage(f"{tr('已更新 · ')}{len(files)}{tr(' 份本地归档')}", 8000)
        if self.backdrop.error:
            self.statusBar().showMessage(tr('原背景图片无法读取，已显示默认背景。可在偏好设置中重新选择。'))

    def load_sessions(self):
        self.session_table.show_empty(tr('正在读取会话记录…\n您可以继续浏览归档文件。'))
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
        self.agent_filter.addItems([tr('全部 Agent')] + agents)
        self.agent_filter.setCurrentText(current if current in agents else tr('全部 Agent'))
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
            title.setData(Qt.ItemDataRole.UserRole + 1, tr('含思考内容  ·  ') + item.name if item.thinking else item.name)
            title.setToolTip(item.path)
            table.setItem(row, 0, title)
            table.setItem(row, 1, QTableWidgetItem(item.agent_label))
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
        table.show_empty(tr('没有找到匹配的归档\n换一个关键词，或点击「立即扫描」开始归档。'))
        self.selection_changed()

    def render_sessions(self):
        query = self.search.text().strip().casefold()
        agent = self.agent_filter.currentText()
        rows = [row for row in self.sessions if (agent == tr('全部 Agent') or row[0] == agent)
                and (not query or any(query in str(row[i]).casefold() for i in (0, 1, 2, 3, 7))
                     or query in getattr(row, "agent_label", row[0]).casefold())]
        table = self.session_table
        table.blockSignals(True)
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            title = QTableWidgetItem(row[2] or tr('未命名会话'))
            title.setData(Qt.ItemDataRole.UserRole, row)
            title.setData(Qt.ItemDataRole.UserRole + 1, row[1])
            title.setToolTip(row[1] + "\n" + row[7])
            table.setItem(i, 0, title)
            table.setItem(i, 1, QTableWidgetItem(getattr(row, "agent_label", row[0])))
            table.setItem(i, 2, NumberItem(row[6]))
            table.setItem(i, 3, QTableWidgetItem(row[5]))
        table.setSortingEnabled(True)
        if not getattr(self, "_sessions_sorted", False):
            table.sortItems(3, Qt.SortOrder.DescendingOrder)
            self._sessions_sorted = True
        table.blockSignals(False)
        table.show_empty(tr('暂无匹配的会话\n试试其他项目名称或 Agent。') if self.session_loaded else tr('正在读取会话记录…'))
        self.selection_changed()

    def selected_files(self):
        return [self.file_table.item(index.row(), 0).data(Qt.ItemDataRole.UserRole)
                for index in self.file_table.selectionModel().selectedRows()
                if self.file_table.item(index.row(), 0)]

    def selection_changed(self):
        if self.current_page in (2, 3):
            return
        table = self.file_table if self.current_page == 0 else self.session_table
        rows = table.selectionModel().selectedRows()
        count = table.rowCount()
        self.result_label.setText(f"{count}{tr(' 份归档')}" if self.current_page == 0 else f"{count}{tr(' 个会话')}")
        self.delete_button.setVisible(self.current_page == 0 and bool(rows))
        if not rows:
            self.clear_detail()
            return
        self.result_label.setText(self.result_label.text() + f"{tr('  ·  已选 ')}{len(rows)}{tr(' 项')}")
        item = table.item(rows[0].row(), 0).data(Qt.ItemDataRole.UserRole)
        if self.current_page == 0:
            self.detail_badge.setText(item.extension.upper())
            self.detail_title.setText(item.title)
            size = f"{item.size / 1024:.1f} KB" if item.size < 1024 * 1024 else f"{item.size / 1024 / 1024:.1f} MB"
            self.detail_meta.setText(f"Agent       {item.agent_label}{tr('\n消息数     ')}{item.messages if item.messages >= 0 else tr('未知')}{tr('\n文件大小  ')}{size}{tr('\n更新时间  ')}{item.modified_text}{tr('\n思考内容  ')}{tr('包含') if item.thinking else tr('不包含')}")
            self.preview.setPlainText(read_preview(item.path))
        else:
            self.detail_badge.setText(item[0])
            self.detail_title.setText(item[2] or tr('未命名会话'))
            self.detail_meta.setText(f"Agent       {getattr(item, 'agent_label', item[0])}\n{tr('消息数     ')}{item[6]}{tr('\n开始时间  ')}{item[4]}{tr('\n最后更新  ')}{item[5]}{tr('\n\n项目\n')}{item[1]}")
            self.preview.setPlainText(f"Session ID\n{item[7]}{tr('\n\n项目路径\n')}{item[8]}")
        self.open_button.setEnabled(True)

    def clear_detail(self):
        self.detail_badge.setText(tr('本地文件') if self.current_page != 1 else tr('会话记录'))
        self.detail_title.setText(tr('选择一份归档') if self.current_page != 1 else tr('选择一个会话'))
        self.detail_meta.setText(tr('选择列表中的记录，查看详细信息。\n双击可直接打开完整文件。'))
        self.preview.clear()
        self.open_button.setEnabled(False)

    def toggle_detail(self):
        self.detail.setVisible(not self.detail.isVisible())

    def archive_menu(self):
        menu = QMenu(self)
        menu.addAction(tr('全选当前文件'), self.file_table.selectAll)
        menu.addAction(tr('取消选择'), self.file_table.clearSelection)
        submenu = menu.addMenu(tr('思考内容筛选'))
        for text in (tr('全部内容'), tr('不含思考内容'), tr('含思考内容')):
            action = submenu.addAction(text)
            action.setCheckable(True)
            action.setChecked(self.thinking_filter == text)
            action.triggered.connect(lambda checked=False, value=text: self.set_thinking_filter(value))
        menu.addSeparator()
        menu.addAction(tr('清理小会话…'), self.prune)
        menu.exec(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))

    def set_thinking_filter(self, value):
        self.thinking_filter = value
        self.more_button.setToolTip(tr('思考内容：') + value)
        self.render_files()

    def table_context_menu(self, point):
        table = self.file_table if self.current_page == 0 else self.session_table
        index = table.indexAt(point)
        if not index.isValid():
            return
        if not table.selectionModel().isRowSelected(index.row(), table.rootIndex()):
            table.selectRow(index.row())
        menu = QMenu(self)
        menu.addAction(tr('打开完整文件'), self.open_selected)
        menu.addAction(tr('打开所在文件夹'), self.open_selected_folder)
        if self.current_page == 0:
            menu.addSeparator()
            menu.addAction(tr('删除选中文件…'), self.delete_selected)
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
        archive_stem = getattr(row, "archive_stem", "")
        stems = {archive_stem} if archive_stem else {tail, tail + "-" + sid, tail + "-" + row[2]}
        match = next((item.path for item in self.files if item.agent.casefold() == row[0].casefold()
                      and Path(item.name).stem in stems), None)
        return match

    def open_selected(self):
        path = self.selected_path()
        if path:
            self.open_path(path)
        elif self.current_page == 1:
            self.statusBar().showMessage(tr('尚未找到此会话的归档文件，请先扫描，或查看对应项目目录。'), 8000)

    def open_selected_folder(self):
        path = self.selected_path()
        self.open_path(str(Path(path).parent) if path else self.output_root)

    def open_path(self, path):
        if not os.path.exists(path):
            self.statusBar().showMessage(tr('文件或目录不存在，请刷新后重试。'), 7000)
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.abspath(path))):
            QMessageBox.warning(self, tr('无法打开'), tr('系统未能打开这个文件或目录。'))

    def scan(self):
        if self.backend_busy():
            return
        formats = [ext for ext, check in self.formats.items() if check.isChecked()]
        if not formats:
            QMessageBox.information(self, tr('请选择输出格式'), tr('请在偏好设置中至少保留一种输出格式。'))
            return
        thinking = self.thinking.isChecked()
        self.statusBar().showMessage(tr('正在扫描并归档，您可以继续浏览…'))
        self.scan_button.setText(tr('正在归档…'))

        def work():
            changed = formats != config.OUTPUT_FORMATS or thinking != config.INCLUDE_THINKING
            config.set_options(formats=formats, include_thinking=thinking)
            core.scan_and_save(reset=changed)

        def done(_):
            self.session_loaded = False
            self.refresh()
            self.statusBar().showMessage(tr('扫描完成，本地归档已更新。'), 8000)

        self.run_job("scan", work, done)

    def delete_selected(self):
        files = self.selected_files()
        if not files:
            return
        answer = QMessageBox.question(self, tr('删除归档文件'),
            f"{tr('确定删除选中的 ')}{len(files)}{tr(' 份本地归档吗？\n源会话不会改动。此操作无法撤销。')}",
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
            QMessageBox.warning(self, tr('部分文件未删除'), "\n".join(errors[:3]))
        self.refresh()

    def prune(self):
        if self.backend_busy():
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(tr('清理小会话'))
        layout = vertical(dialog, (24, 24, 24, 24), 18)
        layout.addWidget(label(tr('清理长期闲置的小会话归档'), "SectionTitle"))
        layout.addWidget(label(tr('只删除符合条件的导出文件，源会话保留。清理后不会自动重新生成。'), "Muted", True))
        form = QFormLayout()
        messages = QSpinBox()
        messages.setRange(0, 100000)
        messages.setValue(config.MIN_MESSAGES)
        hours = QDoubleSpinBox()
        hours.setRange(0, 100000)
        hours.setValue(config.PRUNE_AFTER_HOURS)
        form.addRow(tr('消息数不超过'), messages)
        form.addRow(tr('已闲置（小时）'), hours)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr('查找可清理文件'))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr('取消'))
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        options = dict(min_messages=messages.value(), hours=hours.value())

        def inspect():
            state = core.load_state()
            details = {}
            files = core.prune_exports(state, dry_run=True, details=details, **options)
            return files, details

        def confirm(result):
            from .i18n import LANG
            files, details = result
            summary = core.format_prune_feedback(details, language=LANG, preview=True)
            if not files:
                self.statusBar().showMessage(summary, 15000)
                QMessageBox.information(self, tr('清理结果'), summary)
                return
            names = "\n".join(Path(path).name for path in files[:6])
            if QMessageBox.question(self, tr('确认清理'), summary + "\n\n" + f"{tr('将删除 ')}{len(files)}{tr(' 份归档，且不会自动重新生成。\n\n')}{names}",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            def remove():
                result = {}
                core.prune_and_save(details=result, approved_files=files, **options)
                return result
            def done(result):
                self.refresh()
                text = core.format_prune_feedback(result, language=LANG)
                self.statusBar().showMessage(text, 15000)
                (QMessageBox.warning if result.get("errors") else QMessageBox.information)(self, tr('清理结果'), text)
            self.run_job("prune", remove, done)

        self.run_job("prune-preview", inspect, confirm)

    def change_language(self, index):
        from . import i18n
        lang = self.lang_combo.itemData(index)
        if lang and lang != i18n.LANG:
            i18n.save_lang(lang)
            self.statusBar().showMessage(
                tr('切换后重启界面生效。') if lang == "zh"
                else "Takes effect after restarting the UI.", 8000)

    def save_export_options(self):
        if not hasattr(self, "thinking"):
            return
        formats = [ext for ext, check in self.formats.items() if check.isChecked()]
        if not formats:
            self.formats["md"].blockSignals(True)
            self.formats["md"].setChecked(True)
            self.formats["md"].blockSignals(False)
            formats = ["md"]
            self.statusBar().showMessage(tr('至少保留一种输出格式，已保留 Markdown。'), 6000)
        self.persist(output_formats=formats, include_thinking=self.thinking.isChecked())

    def persist(self, **changes):
        try:
            save_settings(self.settings_path, changes)
        except OSError as exc:
            QMessageBox.warning(self, tr('设置未能保存'), str(exc))
            return False
        self.settings.update(changes)
        return True

    def appearance(self):
        dialog = AppearanceDialog(self.settings, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if self.persist(**dialog.settings):
                self.apply_appearance(self.settings)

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
        self.service_title.setText(tr('●  守护运行中') if running else tr('○  守护已停止'))
        self.service_title.setStyleSheet("color: " + self.tokens["positive" if running else "muted"] + ";")
        self.service_note.setText(tr('代理连接正常 · 自动归档') if proxy else tr('代理未连接') if running else tr('启动后自动记录对话'))
        if running:
            proxy_status = tr('代理连接正常') if proxy else tr('代理未连接，请检查服务')
            description = f"{tr('进程 ')}{pid} · {proxy_status}"
        else:
            description = tr('服务已停止，手动扫描仍可使用。')
        self.service_description.setText(description)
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
        for title, action in ((tr('启动守护'), "start"), (tr('停止守护'), "stop"), (tr('重启守护'), "restart")):
            item = menu.addAction(title)
            item.triggered.connect(lambda checked=False, a=action: self.service_action(a))
        menu.addSeparator()
        menu.addAction(tr('查看运行日志'), self.show_logs)
        menu.addAction(tr('打开偏好设置'), lambda: self.navigate(2))
        menu.exec(self.cursor().pos())

    def show_logs(self):
        from ..diagnostics import read_log_tail
        existing = getattr(self, "log_dialog", None)
        if existing is not None:
            existing.show()
            existing.raise_()
            existing.activateWindow()
            return
        dialog = QDialog(self)
        self.log_dialog = dialog
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle(tr('运行日志'))
        dialog.resize(900, 580)
        box = vertical(dialog, (20, 20, 20, 20), 12)
        box.addWidget(label(config.LOG_FILE, "Muted", True))
        preview = QPlainTextEdit()
        preview.setReadOnly(True)
        box.addWidget(preview, 1)
        def refresh():
            try:
                preview.setPlainText(read_log_tail(300) or tr('暂无运行日志。'))
                preview.verticalScrollBar().setValue(preview.verticalScrollBar().maximum())
            except OSError as exc:
                preview.setPlainText(str(exc))
        actions = horizontal()
        actions.addWidget(button(tr('刷新'), "refresh", refresh))
        actions.addWidget(button(tr('打开日志文件'), "folder", lambda: self.open_path(config.LOG_FILE)))
        actions.addStretch()
        actions.addWidget(button(tr('关闭'), callback=dialog.close))
        box.addLayout(actions)
        timer = QTimer(dialog)
        timer.timeout.connect(refresh)
        timer.start(3000)
        dialog.destroyed.connect(lambda: setattr(self, "log_dialog", None))
        refresh()
        dialog.show()

    def create_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(self.windowIcon() if not self.windowIcon().isNull() else icon("library"), self)
        self.tray.setToolTip(tr('agentlog · 本地对话归档'))
        menu = QMenu(self)
        menu.addAction(tr('打开 agentlog'), self.restore)
        menu.addAction(tr('立即扫描'), self.scan)
        menu.addAction(tr('导出目录'), lambda: self.open_path(self.output_root))
        menu.addAction(tr('查看运行日志'), self.show_logs)
        menu.addSeparator()
        menu.addAction(tr('退出界面'), self.quit_app)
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
            self.statusBar().showMessage(tr('操作尚未完成，请稍后退出；可先最小化窗口。'), 6000)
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
    from .i18n import load_lang
    load_lang()
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("agentlog")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    window = DesktopWindow()
    screen = app.primaryScreen().availableGeometry()
    window.resize(min(1380, screen.width() - 80), min(880, screen.height() - 70))
    window.show()
    return app.exec()
