"""Small, consistently drawn Qt controls for the agentlog desktop."""
from PyQt6.QtCore import QByteArray, QRect, QSize, Qt
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PyQt6.QtSvg import QSvgRenderer
from .i18n import tr
from PyQt6.QtWidgets import (
    QApplication, QFrame, QLabel, QStyle, QStyledItemDelegate,
    QStyleOptionViewItem, QTableWidget, QTableWidgetItem,
)
from .appearance import make_tokens, rgba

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
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5" y="5" width="14" height="14" rx="1"/>',
    "restore": '<path d="M8 8V4h12v12h-4"/><rect x="4" y="8" width="12" height="12" rx="1"/>',
    "close": '<path d="m6 6 12 12M18 6 6 18"/>',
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


def widget_tokens(widget):
    current = widget
    while current is not None:
        tokens = current.property("appearanceTokens")
        if tokens:
            return tokens
        current = current.parentWidget()
    return make_tokens({"color_scheme": "dark"})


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
        title = index.data(Qt.ItemDataRole.DisplayRole) or tr('未命名会话')
        subtitle = index.data(Qt.ItemDataRole.UserRole + 1) or ""
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = option.rect
        tile = QRect(rect.x() + 16, rect.y() + 14, 34, 34)
        painter.setPen(Qt.PenStyle.NoPen)
        tokens = widget_tokens(self.parent())
        tile_color = QColor(tokens["accent"])
        tile_color.setAlpha(35)
        painter.setBrush(tile_color)
        painter.drawRoundedRect(tile, 8, 8)
        icon("file", tokens["accent"], 18).paint(painter, tile.adjusted(8, 8, -8, -8))
        text_rect = rect.adjusted(64, 10, -16, -31)
        font = painter.font()
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(tokens["text"]))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter,
                         painter.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, text_rect.width()))
        font.setPointSizeF(max(8, font.pointSizeF() - 1))
        font.setWeight(QFont.Weight.Normal)
        painter.setFont(font)
        painter.setPen(QColor(tokens["muted"]))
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
        tokens = widget_tokens(self.parent())
        colors = COLORS if tokens["dark"] else {"claude": "#7c421d", "opencode": "#20584c",
                                                 "pi": "#59428c", "codebuddy": "#665a14"}
        family = "codex" if text.lower().startswith("codex") else text.lower()
        color = QColor(colors.get(family, tokens["muted"]))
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


def stylesheet(opacity=.28, tokens=None):
    t = dict(tokens or make_tokens({"panel_opacity": opacity, "color_scheme": "dark"}))
    surface, alpha = t["surface"], max(.08, min(1, opacity))
    values = {
        "TEXT": t["text"], "MUTED": t["muted"], "ACCENT": t["accent"],
        "ONACCENT": t["on_accent"], "BORDER": t["border"], "DANGER": t["danger"],
        "PANEL": rgba(surface, alpha), "SIDEBAR": rgba(surface, alpha * .55),
        "READING": rgba(surface, min(.96, alpha + .16)),
        "FIELD": rgba(surface, min(.98, alpha + .24)),
        "POPUP": rgba(surface, .98), "HOVER": rgba(t["accent"], .14),
        "SELECTED": rgba(t["accent"], .25), "TILE": t["tile"],
    }
    css = """
    QWidget { color: @TEXT; font-family: "Microsoft YaHei UI", "Segoe UI"; font-size: 13px; }
    QMainWindow { background: transparent; }
    QDialog { background: @POPUP; }
    QLabel { background: transparent; border: none; }
    QLabel#Muted, QLabel#DetailKey { color: @MUTED; }
    QLabel#SectionLabel { color: @MUTED; font-size: 11px; font-weight: 600; }
    QLabel#PageTitle { font-size: 27px; font-weight: 650; color: @TEXT; }
    QLabel#SectionTitle { font-size: 17px; font-weight: 600; }
    QLabel#Brand { font-family: "Segoe UI"; font-size: 23px; font-weight: 700; letter-spacing: -1px; }
    QLabel#Metric { font-family: "Segoe UI"; font-size: 27px; font-weight: 600; }
    QLabel#DetailTitle { font-size: 16px; font-weight: 600; }
    QLabel#EmptyState { color: @MUTED; font-size: 14px; background: transparent; }
    QFrame#TitleBar { background: @SIDEBAR; border-bottom: 1px solid @BORDER; }
    QFrame#Sidebar { background: @SIDEBAR; border-right: 1px solid @BORDER; }
    QFrame#Panel, QFrame#Detail { background: @PANEL; border: 1px solid @BORDER; border-radius: 12px; }
    QFrame#Stat { background: @SIDEBAR; border: 1px solid @BORDER; border-radius: 12px; }
    QFrame#Service { background: @PANEL; border: 1px solid @BORDER; border-radius: 10px; }
    QFrame#Line { background: @BORDER; max-height: 1px; border: none; }
    QPushButton, QToolButton { background: @FIELD; color: @TEXT; border: 1px solid @BORDER;
        border-radius: 7px; padding: 8px 14px; min-height: 18px; }
    QPushButton:hover, QToolButton:hover { background: @HOVER; border-color: @ACCENT; }
    QPushButton:pressed, QToolButton:pressed { background: @SELECTED; }
    QPushButton:disabled, QToolButton:disabled { color: @MUTED; background: @PANEL; border-color: @BORDER; }
    QPushButton:focus, QToolButton:focus { border-color: @ACCENT; }
    QPushButton#Primary { color: @ONACCENT; background: @ACCENT; border-color: @ACCENT; font-weight: 600; }
    QPushButton#Primary:hover { border-color: @TEXT; }
    QPushButton#Primary:disabled { color: @MUTED; background: @PANEL; border-color: @BORDER; }
    QPushButton#Ghost { background: transparent; border-color: transparent; color: @MUTED; }
    QPushButton#Ghost:hover { background: @HOVER; color: @TEXT; }
    QPushButton#Danger { color: @DANGER; background: @PANEL; border-color: @BORDER; }
    QPushButton#Danger:hover { background: @HOVER; }
    QPushButton#Nav { text-align: left; background: transparent; color: @MUTED; border: 1px solid transparent;
        padding: 12px 16px; font-size: 14px; }
    QPushButton#Nav:hover { background: @HOVER; color: @TEXT; }
    QPushButton#Nav:checked { color: @TEXT; background: @SELECTED; border-color: @BORDER; font-weight: 600; }
    QPushButton#WindowControl { background: transparent; border: none; border-radius: 0; padding: 0; min-height: 0; }
    QPushButton#WindowControl:hover { background: @HOVER; }
    QPushButton#WindowClose { background: transparent; border: none; border-radius: 0; padding: 0; min-height: 0; }
    QPushButton#WindowClose:hover { background: rgba(190,40,65,160); }
    QPushButton#Swatch { min-height: 34px; padding: 2px 8px; border-radius: 7px; }
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QDateEdit { background: @FIELD; border: 1px solid @BORDER;
        border-radius: 7px; padding: 8px 11px; min-height: 19px; selection-background-color: @SELECTED; }
    QLineEdit:focus, QComboBox:focus { border-color: @ACCENT; }
    QComboBox { padding-right: 28px; }
    QComboBox::drop-down { border: none; width: 23px; }
    QComboBox QAbstractItemView { color: @TEXT; background: @POPUP; border: 1px solid @BORDER;
        selection-background-color: @SELECTED; padding: 5px; }
    QTableWidget { background: transparent; alternate-background-color: transparent; border: none;
        gridline-color: transparent; selection-background-color: @SELECTED; selection-color: @TEXT; outline: 0; }
    QTableWidget::item { padding: 10px 12px; border: none; border-bottom: 1px solid @BORDER; }
    QTableWidget::item:hover { background: @HOVER; }
    QTableWidget::item:selected { background: @SELECTED; }
    QTreeWidget { background: @READING; color: @TEXT; border: 1px solid @BORDER;
        border-radius: 8px; selection-background-color: @SELECTED; selection-color: @TEXT; outline: 0; }
    QTreeWidget::item { padding: 10px 5px; border-bottom: 1px solid @BORDER; }
    QTreeWidget::item:hover { background: @HOVER; }
    QTreeWidget::item:selected { background: @SELECTED; }
    QCalendarWidget QWidget { background: @POPUP; color: @TEXT; }
    QCalendarWidget QAbstractItemView { background: @POPUP; color: @TEXT;
        selection-background-color: @ACCENT; selection-color: @ONACCENT; }
    QHeaderView { background: transparent; }
    QHeaderView::section { background: @READING; color: @MUTED; font-size: 12px;
        border: none; padding: 12px; border-bottom: 1px solid @BORDER; }
    QTableCornerButton::section { background: @READING; border: none; }
    QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
    QScrollBar::handle:vertical { background: @BORDER; border-radius: 3px; min-height: 35px; }
    QScrollBar:horizontal { background: transparent; height: 8px; margin: 2px; }
    QScrollBar::handle:horizontal { background: @BORDER; border-radius: 3px; min-width: 35px; }
    QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
    QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
    QPlainTextEdit { background: @READING; color: @TEXT; border: 1px solid @BORDER;
        border-radius: 8px; padding: 10px; font-size: 12px; }
    QCheckBox { color: @TEXT; spacing: 9px; background: transparent; }
    QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid @MUTED; border-radius: 4px; background: @FIELD; }
    QCheckBox::indicator:checked { background: @ACCENT; border-color: @ACCENT; }
    QMenu { color: @TEXT; background: @POPUP; border: 1px solid @BORDER; border-radius: 8px; padding: 5px; }
    QMenu::item { padding: 9px 25px 9px 13px; border-radius: 5px; }
    QMenu::item:selected { background: @SELECTED; }
    QMenu::item:disabled { color: @MUTED; }
    QToolTip { color: @TEXT; background: @POPUP; border: 1px solid @BORDER; padding: 6px; }
    QStatusBar { background: @SIDEBAR; color: @MUTED; border-top: 1px solid @BORDER; font-size: 11px; }
    QStatusBar::item { border: none; }
    QSlider::groove:horizontal { height: 4px; background: @BORDER; border-radius: 2px; }
    QSlider::sub-page:horizontal { background: @ACCENT; border-radius: 2px; }
    QSlider::handle:horizontal { width: 14px; margin: -5px 0; background: @ACCENT; border-radius: 7px; }
    QProgressBar { border: none; background: @BORDER; height: 3px; }
    QProgressBar::chunk { background: @ACCENT; }
    QScrollArea, QScrollArea > QWidget > QWidget, QStackedWidget { background: transparent; border: none; }
    """
    for key, value in values.items():
        css = css.replace("@" + key, value)
    return css
