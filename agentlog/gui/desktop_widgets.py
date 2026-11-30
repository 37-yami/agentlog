"""Small, consistently drawn Qt controls for the agentlog desktop."""
from PyQt6.QtCore import QByteArray, QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication, QFrame, QLabel, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTableWidget, QTableWidgetItem,
)

COLORS = {"claude": "#d8b49f", "opencode": "#afc9c0", "pi": "#c8bbef",
          "codebuddy": "#cec69d"}

PATHS = {
    "library": '<rect x="4" y="3" width="16" height="18" rx="3"/><path d="M8 8h8M8 12h6M8 16h4"/>',
    "sessions": '<rect x="3" y="4" width="18" height="14" rx="3"/><path d="m7 18-2 3M7 9h10M7 13h6"/>',
    "settings": '<path d="m10 3 4 0 1 3 3 1 3 3-2 3 0 3-3 2-3-1-3 1-3-2 0-3-2-3 3-3 3-1Z"/><circle cx="12" cy="12" r="3"/>',
    "folder": '<path d="M3 7V5a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/><path d="M3 9h18"/>',
    "search": '<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>',
    "refresh": '<path d="M20 8a8 8 0 1 0 0 8M20 3v5h-5"/>',
    "scan": '<path d="M8 3H4a1 1 0 0 0-1 1v4m13-5h4a1 1 0 0 1 1 1v4M3 16v4a1 1 0 0 0 1 1h4m8 0h4a1 1 0 0 0 1-1v-4M3 12h18"/>',
    "file": '<path d="M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10Z"/><path d="M13 3v7h7M8 14h8M8 17h5"/>',
    "more": '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
    "open": '<path d="M14 3h7v7m0-7L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
    "power": '<path d="M12 2v10M7 5a9 9 0 1 0 10 0"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    "agents": '<rect x="4" y="6" width="16" height="15" rx="4"/><path d="M12 6V3M9 14h.01M15 14h.01M8 18h8M1 12v4m22-4v4"/>',
    "chevron": '<path d="m9 5 7 7-7 7"/>',
    "trash": '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
    "check": '<path d="m5 12 4 4L19 6"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v6m0-10v.01"/>',
}


def icon(name, color="#aaa7b1", size=20):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           f'fill="none" stroke="{color}" stroke-width="1.65" '
           'stroke-linecap="round" stroke-linejoin="round">' + PATHS[name] + '</svg>')
    pixmap = QPixmap(size * 2, size * 2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(QByteArray(svg.encode())).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


def label(text, name="", wrap=False):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    return widget


def panel(name="Panel"):
    widget = QFrame()
    widget.setObjectName(name)
    return widget


class Table(QTableWidget):
    def __init__(self, headers, parent=None):
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.setShowGrid(False)
        self.setAlternatingRowColors(False)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(62)
        self.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.horizontalHeader().setFixedHeight(43)
        self.horizontalHeader().setHighlightSections(False)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSortingEnabled(True)
        self.empty = label("", "EmptyState", True)
        self.empty.setParent(self.viewport())
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.empty.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.empty.setGeometry(self.viewport().rect().adjusted(30, 20, -30, -20))

    def show_empty(self, text):
        self.empty.setText(text)
        self.empty.setVisible(self.rowCount() == 0)


class NumberItem(QTableWidgetItem):
    def __init__(self, value, text=None):
        super().__init__(str(value) if text is None else text)
        self.value = value

    def __lt__(self, other):
        if isinstance(other, NumberItem):
            return self.value < other.value
        return super().__lt__(other)


class TitleDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        options = QStyleOptionViewItem(option)
        self.initStyleOption(options, index)
        options.text = ""
        options.icon = QIcon()
        QApplication.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, options, painter)
        title = index.data(Qt.ItemDataRole.DisplayRole) or "未命名会话"
        subtitle = index.data(Qt.ItemDataRole.UserRole + 1) or ""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        tile = QRect(rect.x() + 16, rect.y() + 14, 34, 34)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#302c3c"))
        painter.drawRoundedRect(tile, 8, 8)
        icon("file", "#c6b7f2", 18).paint(painter, tile.adjusted(8, 8, -8, -8))
        text_rect = rect.adjusted(64, 10, -16, -31)
        font = painter.font()
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor("#efedf3"))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, text_rect.width()))
        font.setPointSizeF(max(8, font.pointSizeF() - 1))
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor("#93909d"))
        text_rect = rect.adjusted(64, 32, -16, -10)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(subtitle, Qt.TextElideMode.ElideMiddle, text_rect.width()))
        painter.restore()


class AgentDelegate(QStyledItemDelegate):
    def paint(self, painter, option, index):
        options = QStyleOptionViewItem(option)
        self.initStyleOption(options, index)
        options.text = ""
        QApplication.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, options, painter)
        text = index.data() or ""
        color = QColor(COLORS.get(text.lower(), "#b7b3c4"))
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRect(option.rect.x() + 8, option.rect.center().y() - 12,
                      max(65, painter.fontMetrics().horizontalAdvance(text) + 22), 25)
        tint = QColor(color)
        tint.setAlpha(20)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(tint)
        painter.drawRoundedRect(rect, 6, 6)
        painter.setPen(color)
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


def stylesheet(opacity=.94):
    alpha = round(max(.72, min(1, opacity)) * 255)
    return '''
    QWidget { color: #e9e7ee; font-family: "Microsoft YaHei UI", "Segoe UI"; font-size: 13px; }
    QMainWindow, QDialog { background: #141416; }
    QLabel { background: transparent; border: none; }
    QLabel#Muted, QLabel#DetailKey { color: #928f9c; }
    QLabel#SectionLabel { color: #77737f; font-size: 11px; font-weight: 600; }
    QLabel#PageTitle { font-size: 27px; font-weight: 650; color: #f5f3f8; }
    QLabel#SectionTitle { font-size: 17px; font-weight: 600; }
    QLabel#Brand { font-family: "Segoe UI"; font-size: 23px; font-weight: 700; letter-spacing: -1px; }
    QLabel#Metric { font-family: "Segoe UI"; font-size: 27px; font-weight: 600; }
    QLabel#DetailTitle { font-size: 16px; font-weight: 600; }
    QLabel#EmptyState { color: #a8a3b3; line-height: 2; font-size: 14px; background: transparent; }
    QFrame#Sidebar { background: #19191c; border-right: 1px solid #2a292e; }
    QFrame#Panel, QFrame#Detail, QFrame#Stat { background: rgba(29,28,33,ALPHA); border: 1px solid #343139; border-radius: 12px; }
    QFrame#Service { background: #222125; border: 1px solid #333037; border-radius: 10px; }
    QFrame#Line { background: #343139; max-height: 1px; border: none; }
    QPushButton, QToolButton { background: #2b292f; color: #dcd8e4; border: 1px solid #403b47;
        border-radius: 7px; padding: 8px 14px; min-height: 18px; }
    QPushButton:hover, QToolButton:hover { background: #35313c; border-color: #5a5167; }
    QPushButton:pressed, QToolButton:pressed { background: #211e28; }
    QPushButton:disabled, QToolButton:disabled { color: #68636f; background: #26232b; border-color: #302c36; }
    QPushButton:focus, QToolButton:focus { border-color: #bca9ed; }
    QPushButton#Primary { color: #211c2d; background: #c5b4f1; border-color: #c5b4f1; font-weight: 600; }
    QPushButton#Primary:hover { background: #d5c7f7; }
    QPushButton#Primary:disabled { color: #777080; background: #3b3449; border-color: #3b3449; }
    QPushButton#Ghost { background: transparent; border-color: transparent; color: #aba5b5; }
    QPushButton#Ghost:hover { background: #2b2831; color: #e7e1ef; }
    QPushButton#Danger { color: #e6a1aa; background: transparent; border-color: #54343e; }
    QPushButton#Danger:hover { background: #3b2830; }
    QPushButton#Nav { text-align: left; background: transparent; color: #a49fac; border: 1px solid transparent;
        padding: 12px 16px; font-size: 14px; }
    QPushButton#Nav:hover { background: #252329; color: #e4dfed; }
    QPushButton#Nav:checked { color: #e2d7fc; background: #30293e; border-color: #443653; font-weight: 600; }
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox { background: #232126; border: 1px solid #3e3945;
        border-radius: 7px; padding: 8px 11px; min-height: 19px; selection-background-color: #59486f; }
    QLineEdit:focus, QComboBox:focus { border-color: #b6a0df; }
    QLineEdit { color: #e6e0ef; }
    QComboBox { padding-right: 28px; }
    QComboBox::drop-down { border: none; width: 23px; }
    QComboBox QAbstractItemView { background: #29252f; border: 1px solid #4b4256; selection-background-color: #493c5e; padding: 5px; }
    QTableWidget { background: transparent; alternate-background-color: transparent; border: none;
        gridline-color: transparent; selection-background-color: #373043; selection-color: #f0eafa; outline: 0; }
    QTableWidget::item { padding: 10px 12px; border: none; border-bottom: 1px solid rgba(110,100,125,22); }
    QTableWidget::item:hover { background: rgba(128,110,155,16); }
    QTableWidget::item:selected { background: #373043; }
    QHeaderView { background: transparent; }
    QHeaderView::section { background: #242127; color: #9c95a7; font-size: 12px;
        border: none; padding: 12px; border-bottom: 1px solid #38313f; }
    QTableCornerButton::section { background: #242127; border: none; }
    QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
    QScrollBar::handle:vertical { background: #49414f; border-radius: 3px; min-height: 35px; }
    QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
    QScrollBar::handle:horizontal { background: #49414f; border-radius: 3px; min-width: 35px; }
    QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
    QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
    QPlainTextEdit { background: #1b191f; color: #b4acbf; border: 1px solid #35303c;
        border-radius: 8px; padding: 10px; font-size: 12px; }
    QCheckBox { color: #c8c1d2; spacing: 9px; background: transparent; }
    QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #686071; border-radius: 4px; background: #211e26; }
    QCheckBox::indicator:checked { background: #bbace5; border-color: #bbace5; image: url(CHECK); }
    QMenu { background: #242128; border: 1px solid #494050; border-radius: 8px; padding: 5px; }
    QMenu::item { padding: 9px 25px 9px 13px; border-radius: 5px; }
    QMenu::item:selected { background: #40344f; }
    QMenu::item:disabled { color: #6d6478; }
    QToolTip { color: #e9e2f3; background: #302938; border: 1px solid #594965; padding: 6px; }
    QStatusBar { background: #19181c; color: #88818f; border-top: 1px solid #302b35; font-size: 11px; }
    QStatusBar::item { border: none; }
    QSlider::groove:horizontal { height: 4px; background: #3c3447; border-radius: 2px; }
    QSlider::sub-page:horizontal { background: #b8a4df; border-radius: 2px; }
    QSlider::handle:horizontal { width: 14px; margin: -5px 0; background: #d8c9f3; border-radius: 7px; }
    QProgressBar { border: none; background: #302938; height: 3px; }
    QProgressBar::chunk { background: #c5b4f1; }
    QScrollArea { background: transparent; border: none; }
    '''.replace("ALPHA", str(alpha)).replace("image: url(CHECK);", "")
