"""Editor for persisted main-tracker appearance settings."""

from PySide6.QtCore import QSettings, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QColorDialog, QDialog, QDialogButtonBox, QPushButton, QSpinBox, QWidget

from question_tracker.ui.dialogs import dialog_layout, divider, form_layout, heading, hint, primary, swatch
from question_tracker.application.tracker_appearance import (
    DEFAULT_APPEARANCE,
    TrackerAppearance,
    load_tracker_appearance,
    save_tracker_appearance,
    tracker_appearance_bounds,
)


class TrackerAppearanceDialog(QDialog):
    appearance_applied = Signal(object)

    def __init__(self, parent: QWidget | None = None, *, settings: QSettings | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tracker Appearance")
        self._settings = settings
        self.controls: dict[str, QSpinBox] = {}
        self.setMinimumWidth(440)
        layout = dialog_layout(self, "Tracker appearance")
        form = form_layout()
        layout.addLayout(form)
        for name, label in (
            ("question_box_size", "Question box size"),
            ("horizontal_question_spacing", "Horizontal question spacing"),
            ("attempt_stack_offset", "History strip thickness"),
            ("hierarchy_heading_text_size", "Question number size"),
            ("letter_text_size", "Subquestion letter size"),
            ("hierarchy_line_thickness", "Hierarchy line thickness"),
            ("label_text_size", "Label text size"),
        ):
            if name == "question_box_size":
                form.addRow(heading("Questions"))
            elif name == "hierarchy_heading_text_size":
                form.addRow(divider())
                form.addRow(heading("Headings and labels"))
            control = QSpinBox()
            control.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
            control.setObjectName(name)
            control.setRange(*tracker_appearance_bounds(name))
            control.setSuffix(" px")
            self.controls[name] = control
            form.addRow(label, control)
        self.label_colour_button = QPushButton()
        self.label_colour_button.setObjectName("label_text_colour")
        self.label_colour_button.clicked.connect(self._choose_label_colour)
        form.addRow("Label text colour", self.label_colour_button)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Apply
            | QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.RestoreDefaults
        )
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).setText("Reset to Defaults")
        self.buttons.button(QDialogButtonBox.StandardButton.RestoreDefaults).clicked.connect(
            lambda: self._populate(DEFAULT_APPEARANCE)
        )
        primary(self.buttons.button(QDialogButtonBox.StandardButton.Ok))
        layout.addWidget(divider())
        layout.addWidget(hint("Apply saves changes, including any reset to defaults. OK saves and closes."))
        layout.addWidget(self.buttons)
        self._populate(load_tracker_appearance(settings))

    def _populate(self, appearance: TrackerAppearance) -> None:
        for name, control in self.controls.items():
            control.setValue(getattr(appearance, name))
        self._set_label_colour(appearance.label_text_colour)

    def apply(self) -> None:
        appearance = TrackerAppearance(
            **{name: control.value() for name, control in self.controls.items()},
            label_text_colour=self.label_colour_button.property("colour"),
        )
        save_tracker_appearance(appearance, self._settings)
        appearance = load_tracker_appearance(self._settings)
        self._populate(appearance)
        self.appearance_applied.emit(appearance)

    def _accept(self) -> None:
        self.apply()
        self.accept()

    def _set_label_colour(self, colour: str) -> None:
        self.label_colour_button.setProperty("colour", colour)
        self.label_colour_button.setText(colour.upper())
        self.label_colour_button.setIcon(swatch(colour))

    def _choose_label_colour(self) -> None:
        colour = QColorDialog.getColor(
            QColor(self.label_colour_button.property("colour")), self, "Label text colour"
        )
        if colour.isValid():
            self._set_label_colour(colour.name())
