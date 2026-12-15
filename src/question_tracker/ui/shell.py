"""Shared neutral palette, control styles and monochrome navigation icons."""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QMenuBar, QPushButton, QSizePolicy,
    QStyle, QStyleOptionButton, QStyleOptionToolButton, QStylePainter, QToolButton,
)


_PATHS = {
    "Label": "M3 3h9l10 10-9 9L3 12ZM8 7a1 1 0 1 0 0 2 1 1 0 1 0 0-2",
    "Link": "M10 14a5 5 0 0 0 7 0l4-4a5 5 0 0 0-7-7l-2 2M14 10a5 5 0 0 0-7 0l-4 4a5 5 0 0 0 7 7l2-2",
    "Undo": "M9 5l-6 6 6 6M3 11h11a6 6 0 0 1 6 6v2",
    "Redo": "M15 5l6 6-6 6M21 11H10a6 6 0 0 0-6 6v2",
    "Back": "M20 12H4M11 5l-7 7 7 7",
    "Forward": "M4 12h16M13 5l7 7-7 7",
    "Home": "M3 10l9-7 9 7v10h-6v-7H9v7H3Z",
    "Tracker": "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
    "Marking": "M13 5H4v15h15v-9M10 11l9-9 3 3-9 9-4 1z",
    "Review": "M3 3v18h18M8 16v-5M13 16V5M18 16V8",
}


def _icon(name, colour):
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
           f'<path d="{_PATHS[name]}" fill="none" stroke="{colour}" stroke-width="1.8" '
           'stroke-linejoin="round" stroke-linecap="round"/></svg>')
    pixmap = QPixmap(36, 36)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    QSvgRenderer(svg.encode()).render(painter)
    painter.end()
    pixmap.setDevicePixelRatio(2)
    return QIcon(pixmap)


class NameButton(QPushButton):
    """Keep the full name for shortcuts, accessibility and drag operations."""

    def __init__(self, text, parent=None):
        super().__init__(text.replace("&", "&&"), parent)
        self.setMinimumWidth(1)

    def paintEvent(self, event):
        option = QStyleOptionButton()
        self.initStyleOption(option)
        rect = self.style().subElementRect(QStyle.SubElement.SE_PushButtonContents, option, self)
        option.text = self.fontMetrics().elidedText(
            self.text().replace("&&", "&"), Qt.TextElideMode.ElideRight, rect.width()
        ).replace("&", "&&")
        painter = QStylePainter(self)
        painter.drawControl(QStyle.ControlElement.CE_PushButton, option)
        painter.end()


class NameDisclosure(QToolButton):
    def paintEvent(self, event):
        option = QStyleOptionToolButton()
        self.initStyleOption(option)
        option.text = self.fontMetrics().elidedText(
            self.text().replace("&&", "&"), Qt.TextElideMode.ElideRight, max(0, self.width() - 52)
        ).replace("&", "&&")
        painter = QStylePainter(self)
        painter.drawComplexControl(QStyle.ComplexControl.CC_ToolButton, option)
        painter.end()


class NameLabel(QLabel):
    def set_name(self, text):
        self.setAccessibleName(text)
        self.setText(self.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, self.width()) if self.isVisible() else text)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.accessibleName():
            self.set_name(self.accessibleName())


class NavigationBar(QFrame):
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("navigationBar")
        self.buttons = {}
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(2)
        left, middle, right = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        for group in (left, middle, right):
            group.setSpacing(2)
        layout.addLayout(left, 1)
        layout.addLayout(middle)
        layout.addLayout(right, 1)
        self.menus = QMenuBar(self)
        self.menus.setNativeMenuBar(False)
        self.menus.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        left.addWidget(self.menus)
        right.addStretch()
        for name in ("Back", "Forward", "Home", "Tracker", "Marking", "Review", "Undo", "Redo"):
            button = QToolButton()
            button.setObjectName("nav" + name)
            button.setText(name)
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if name in ("Back", "Forward"):
                group = left
            elif name in ("Undo", "Redo"):
                group = right
                button.setEnabled(False)
            else:
                group = middle
                button.setCheckable(True)
            size = 20 if group is middle else 17
            button.setIconSize(QSize(size, size))
            group.addWidget(button)
            self.buttons[name] = button
        left.addStretch()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.menus.setFixedWidth(self.menus.sizeHint().width())
        compact = self.width() < self.menus.sizeHint().width() + 365
        if compact != getattr(self, "_compact", False):
            self._compact = compact
            self.setStyleSheet("#navigationBar QToolButton { padding: 6px 2px; }" if compact else "")

    def update_history(self, history):
        self.buttons["Back"].setEnabled(history.index > 0)
        self.buttons["Forward"].setEnabled(history.index + 1 < len(history.entries))
        screen = history.current.screen.removeprefix("file_")
        for name, button in self.buttons.items():
            if button.isCheckable():
                button.setChecked(name.lower() == screen)

    def apply_theme(self, dark):
        palette = QPalette()
        bg, panel, ink, muted, line, hover, selected, disabled = (
            ("#202124", "#27292d", "#f2f3f5", "#b6b9c2", "#3b3d43", "#303237", "#41444b", "#858891")
            if dark else
            ("#ffffff", "#fafafb", "#202126", "#60636c", "#e4e5e9", "#f3f4f6", "#e7e9ed", "#9699a1")
        )
        role = QPalette.ColorRole
        for colour, roles in (
            (bg, (role.Window, role.Base)),
            (panel, (role.Button, role.AlternateBase, role.ToolTipBase)),
            (ink, (role.WindowText, role.Text, role.ButtonText, role.ToolTipText, role.HighlightedText)),
            (muted, (role.PlaceholderText, role.Link)),
            (line, (role.Mid, role.Dark)),
            (selected, (role.Highlight,)),
        ):
            for item in roles:
                palette.setColor(item, QColor(colour))
        for item in (role.WindowText, role.Text, role.ButtonText):
            palette.setColor(QPalette.ColorGroup.Disabled, item, QColor(disabled))
        window = self.window()
        QApplication.setPalette(palette)
        for name, button in self.buttons.items():
            button.setIcon(_icon(name, ink))
        window.setStyleSheet(f"""
            QMainWindow, QDialog {{ background: {bg}; }}
            QWidget {{ font-family: "Segoe UI"; }}
            QFrame#navigationBar {{ background: {panel}; border-bottom: 1px solid {line}; }}
            #navDivider {{ background: {line}; }}
            QMenuBar {{ background: transparent; spacing: 2px; }}
            QMenuBar::item, #navigationBar QToolButton {{
                background: transparent; border: 1px solid transparent;
                border-radius: 5px; padding: 6px 9px; font-size: 13px;
            }}
            QMenuBar::item:selected, #navigationBar QToolButton:hover {{ background: {hover}; }}
            #navigationBar QToolButton:checked {{ background: {selected}; font-weight: 600; }}
            QMenu {{ background: {bg}; border: 1px solid {line}; padding: 4px; }}
            QMenu::item {{ padding: 5px 26px; border-radius: 4px; }}
            QMenu::item:selected {{ background: {selected}; }}
            QMenu::separator {{ height: 1px; background: {line}; margin: 4px; }}
            QPushButton, QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{
                border: 1px solid {line}; border-radius: 4px; padding: 4px 7px;
            }}
            QPushButton {{ background: {panel}; }}
            QPushButton:hover {{ background: {hover}; }}
            QPushButton:pressed, QPushButton:checked {{ background: {selected}; }}
            #dialogTitle {{ font-size: 19px; font-weight: 600; }}
            #dialogHeading {{ font-size: 14px; font-weight: 600; }}
            #dialogHint {{ color: {muted}; }}
            #dialogDivider {{ background: {line}; }}
            QDialog[toolDialog="true"] QPushButton, QMessageBox QPushButton, QInputDialog QPushButton {{
                padding: 5px 11px;
            }}
            QDialog QPushButton[primary="true"] {{
                background: {ink}; color: {bg}; border-color: {ink}; font-weight: 600;
            }}
            QDialog QPushButton[primary="true"]:hover {{ background: {muted}; border-color: {muted}; }}
            QDialog QPushButton[primary="true"]:disabled {{ background: {line}; color: {disabled}; border-color: {line}; }}
            QDialog[toolDialog="true"] QTreeWidget, QDialog[toolDialog="true"] QListWidget,
            QDialog[toolDialog="true"] QTableWidget {{
                background: {bg}; border: 1px solid {line}; border-radius: 5px;
                selection-background-color: {selected}; selection-color: {ink};
            }}
            QDialog[toolDialog="true"] QTreeWidget::item, QDialog[toolDialog="true"] QListWidget::item {{
                padding: 4px 3px;
            }}
            QDialog[toolDialog="true"] QHeaderView::section {{
                color: {muted}; padding: 6px; border-bottom: 1px solid {line};
            }}
            QDialog[toolDialog="true"] QTableWidget::item {{ padding: 0px 7px; }}
            QDialog QSplitter::handle {{ background: {line}; }}
            QDialog QSplitter::handle:hover {{ background: {muted}; }}
            QDialog QTreeWidget:focus, QDialog QTableWidget:focus, QDialog QListWidget:focus,
            QDialog QPlainTextEdit:focus, QDialog QSpinBox:focus {{ border-color: {muted}; }}
            QInputDialog QLabel, QMessageBox QLabel#qt_msgbox_label {{ padding: 4px 0px 8px; }}
            QInputDialog QLineEdit, QInputDialog QPlainTextEdit, QInputDialog QComboBox {{ min-width: 280px; }}
            QInputDialog QPlainTextEdit {{ min-height: 110px; }}
            #reviewHeading {{ font-size: 22px; font-weight: 600; }}
            #reviewCount, #reviewEmpty {{ color: {muted}; }}
            QPushButton#reviewStatus {{ background: transparent; border-color: transparent; }}
            QPushButton#reviewStatus:hover {{ background: {hover}; }}
            QPushButton#reviewStatus:checked {{ background: {selected}; }}
            QPushButton#reviewStatus:focus {{ border-color: {muted}; }}
            QTreeWidget#reviewTable {{
                border: 1px solid {line}; border-radius: 5px;
                background: {bg}; outline: none; font-size: 13px;
            }}
            QTreeWidget#reviewTable:focus {{ border-color: {muted}; }}
            QTreeWidget#reviewTable::item {{ padding: 6px 4px; }}
            QTreeWidget#reviewTable::item:hover {{ background: {hover}; }}
            QTreeWidget#reviewTable::item:selected {{ background: {selected}; color: {ink}; }}
            #reviewScreen QHeaderView::section {{
                color: {muted}; padding: 6px 7px; border-bottom: 1px solid {line}; border-right: 1px solid {line};
            }}
            #homeHeading {{ font-size: 26px; font-weight: 600; padding-bottom: 6px; }}
            #moduleYearHeading, #moduleGroupHeading, QPushButton#moduleRow {{
                background: transparent; border: 1px solid transparent;
                border-radius: 5px; padding: 6px 10px; text-align: left;
            }}
            #moduleYearHeading {{ font-size: 16px; font-weight: 600; border-bottom-color: {line}; }}
            #moduleGroupHeading {{ font-size: 13px; font-weight: 600; color: {muted}; }}
            QPushButton#moduleRow {{ font-size: 15px; padding: 4px 10px; }}
            #moduleYearHeading:hover, #moduleGroupHeading:hover, QPushButton#moduleRow:hover {{
                background: {hover};
            }}
            QPushButton:focus, QToolButton:focus, QLineEdit:focus, QComboBox:focus,
            #moduleYearHeading:focus, #moduleGroupHeading:focus, QPushButton#moduleRow:focus {{
                border-color: {muted};
            }}
            QScrollBar:vertical {{ background: transparent; width: 11px; }}
            QScrollBar:horizontal {{ background: transparent; height: 11px; }}
            QScrollBar::handle {{ background: {line}; border-radius: 4px; margin: 2px; }}
            QScrollBar::handle:vertical {{ min-height: 28px; }}
            QScrollBar::handle:horizontal {{ min-width: 28px; }}
            QScrollBar::handle:hover {{ background: {muted}; }}
            QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
            QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
            QDockWidget::title {{ padding: 7px; background: {panel}; }}
            #libraryPath {{ background: {panel}; color: {muted}; }}
            #libraryTabs::pane {{ border: none; border-top: 1px solid {line}; }}
            #libraryTabs QTabBar::tab {{
                padding: 6px 10px; border: none; background: {panel}; color: {muted};
            }}
            #libraryTabs QTabBar::tab:hover {{ background: {hover}; }}
            #libraryTabs QTabBar::tab:selected {{ color: {ink}; background: {selected}; }}
            #libraryTabs QTreeWidget, #libraryTabs QListWidget {{
                background: {bg}; border: 1px solid {line}; border-radius: 4px;
            }}
            #libraryTabs QTreeWidget:focus, #libraryTabs QListWidget:focus {{ border-color: {muted}; }}
            #libraryTabs QTreeWidget::item, #libraryTabs QListWidget::item {{ padding: 3px 1px; }}
            QHeaderView::section {{ background: {panel}; border: none; padding: 4px; }}
        """)
