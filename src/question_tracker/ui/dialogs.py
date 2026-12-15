"""Shared presentation for the application's tools and editors."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QFormLayout, QFrame, QLabel, QPushButton, QVBoxLayout


def heading(text: str) -> QLabel:
    label = QLabel(text)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setObjectName("dialogHeading")
    return label


def hint(text: str) -> QLabel:
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    label.setObjectName("dialogHint")
    label.setWordWrap(True)
    return label


def divider() -> QFrame:
    line = QFrame()
    line.setFixedHeight(1)
    line.setObjectName("dialogDivider")
    return line


def dialog_layout(dialog: QDialog, title: str, description: str = "") -> QVBoxLayout:
    dialog.setProperty("toolDialog", True)
    layout = QVBoxLayout(dialog)
    layout.setContentsMargins(20, 16, 20, 16)
    layout.setSpacing(10)
    label = heading(title)
    label.setObjectName("dialogTitle")
    label.setWordWrap(True)
    layout.addWidget(label)
    if description:
        layout.addWidget(hint(description))
    return layout


def form_layout() -> QFormLayout:
    form = QFormLayout()
    form.setHorizontalSpacing(16)
    form.setVerticalSpacing(8)
    form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return form


def primary(button: QPushButton) -> None:
    button.setProperty("primary", True)
    button.setDefault(True)


def swatch(colour: str) -> QIcon:
    pixmap = QPixmap(14, 14)
    pixmap.fill(QColor(colour))
    return QIcon(pixmap)
