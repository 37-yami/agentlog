"""Wallpaper-integrated window controls, with native move and resize behavior."""
from PyQt6.QtCore import Qt, QSize
from .i18n import tr
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

from .desktop_widgets import icon


class TitleBar(QFrame):
    def __init__(self, window):
        super().__init__()
        self.owner = window
        self.setObjectName("TitleBar")
        self.setFixedHeight(43)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 0, 0, 0)
        layout.setSpacing(10)
        self.symbol = QLabel()
        self.symbol.setProperty("iconName", "library")
        self.symbol.setProperty("iconSize", 16)
        self.symbol.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.symbol)
        self.caption = QLabel(tr('agentlog  ·  对话归档'))
        self.caption.setObjectName("Muted")
        self.caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(self.caption)
        layout.addStretch()
        self.controls = []
        for name, tooltip, callback in (("minimize", tr('最小化'), window.showMinimized),
                                         ("maximize", tr('最大化 / 还原'), self.toggle_maximized),
                                         ("close", tr('关闭到托盘'), window.close)):
            control = QPushButton()
            control.setObjectName("WindowClose" if name == "close" else "WindowControl")
            control.setProperty("iconName", name)
            control.setFixedSize(46, 43)
            control.setIconSize(QSize(16, 16))
            control.setToolTip(tooltip)
            control.setAccessibleName(tooltip)
            control.clicked.connect(callback)
            layout.addWidget(control)
            self.controls.append(control)

    def toggle_maximized(self):
        self.owner.showNormal() if self.owner.isMaximized() else self.owner.showMaximized()
        name = "restore" if self.owner.isMaximized() else "maximize"
        self.controls[1].setProperty("iconName", name)
        tokens = self.owner.property("appearanceTokens")
        self.controls[1].setIcon(icon(name, tokens["icon"], 16))

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.owner.windowHandle():
            self.owner.windowHandle().startSystemMove()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.toggle_maximized()
            event.accept()
        else:
            super().mouseDoubleClickEvent(event)


class ResizeHandle(QWidget):
    def __init__(self, window, edges, cursor):
        super().__init__(window)
        self.edges = edges
        self.setCursor(cursor)
        self.setStyleSheet("background: transparent;")

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.window().windowHandle():
            self.window().windowHandle().startSystemResize(self.edges)
            event.accept()
        else:
            super().mousePressEvent(event)


def create_resize_handles(window):
    edge = Qt.Edge
    cursor = Qt.CursorShape
    handles = [ResizeHandle(window, edges, shape) for edges, shape in (
        (edge.LeftEdge, cursor.SizeHorCursor), (edge.RightEdge, cursor.SizeHorCursor),
        (edge.TopEdge, cursor.SizeVerCursor), (edge.BottomEdge, cursor.SizeVerCursor),
        (edge.LeftEdge | edge.TopEdge, cursor.SizeFDiagCursor),
        (edge.RightEdge | edge.TopEdge, cursor.SizeBDiagCursor),
        (edge.LeftEdge | edge.BottomEdge, cursor.SizeBDiagCursor),
        (edge.RightEdge | edge.BottomEdge, cursor.SizeFDiagCursor))]
    position_resize_handles(window, handles)
    return handles


def position_resize_handles(window, handles):
    w, h, e = window.width(), window.height(), 5
    geometries = ((0, e, e, h - 2 * e), (w - e, e, e, h - 2 * e),
                  (e, 0, w - 2 * e, e), (e, h - e, w - 2 * e, e),
                  (0, 0, e, e), (w - e, 0, e, e), (0, h - e, e, e), (w - e, h - e, e, e))
    for handle, geometry in zip(handles, geometries):
        handle.setGeometry(*geometry)
        handle.setVisible(not window.isMaximized())
        handle.raise_()
