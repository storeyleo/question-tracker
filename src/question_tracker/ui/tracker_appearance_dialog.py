"""Editor for persisted main-tracker appearance settings."""

from dataclasses import replace

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QPushButton, QSlider, QSpinBox, QTabWidget, QWidget,
)

from question_tracker.ui.dialogs import dialog_layout, divider, form_layout, hint, primary, swatch
from question_tracker.application.tracker_appearance import (
    DEFAULT_APPEARANCE,
    TrackerAppearance,
    load_tracker_appearance,
    save_tracker_appearance,
    tracker_appearance_bounds,
)


PRESETS = {
    "Compact": replace(DEFAULT_APPEARANCE, question_box_size=38, horizontal_question_spacing=0,
                       sheet_spacing=1, tab_padding=8, sheet_title_size=12, history_spacing=1,
                       hierarchy_heading_text_size=9, letter_text_size=9, label_text_size=9,
                       label_height=16, bookmark_size=10),
    "Default": DEFAULT_APPEARANCE,
    "Comfortable": replace(DEFAULT_APPEARANCE, question_box_size=62, horizontal_question_spacing=8,
                           wrapped_row_spacing=8, sheet_spacing=18, tab_padding=22, sheet_title_size=16,
                           sheet_note_size=14, hierarchy_heading_text_size=13, letter_text_size=12,
                           label_text_size=12, label_height=30, bookmark_size=15),
}


class TrackerAppearanceDialog(QDialog):
    appearance_previewed = Signal(object)
    appearance_applied = Signal(object)

    def __init__(self, parent: QWidget | None = None, *, settings: QSettings | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tracker Appearance")
        self._settings = settings
        self.controls: dict[str, QSpinBox] = {}
        self.setMinimumWidth(440)
        layout = dialog_layout(self, "Tracker appearance")
        self._populating = False
        self.preview_timer = QTimer(self)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(lambda: self.appearance_previewed.emit(self._values()))
        self.preset = QComboBox()
        self.preset.setAccessibleName("Appearance preset")
        self.preset.addItems([*PRESETS, "Custom"])
        self.preset.activated.connect(self._choose_preset)
        layout.addWidget(self.preset)
        pages = QTabWidget()
        layout.addWidget(pages)
        self.sliders = {}
        for name, label in (
            ("question_box_size", "Box width"),
            ("question_box_height", "Box height"),
            ("horizontal_question_spacing", "Horizontal gap"),
            ("wrapped_row_spacing", "Wrapped row gap"),
            ("sheet_spacing", "Gap between sheets"),
            ("tab_padding", "Tab side padding"),
            ("attempt_stack_offset", "History strip height"),
            ("history_spacing", "History strip gap"),
            ("bookmark_size", "Bookmark size"),
            ("sheet_title_size", "Sheet title size"),
            ("sheet_note_size", "Sheet note size"),
            ("hierarchy_heading_text_size", "Question number size"),
            ("letter_text_size", "Subquestion letter size"),
            ("hierarchy_line_thickness", "Hierarchy line thickness"),
            ("label_height", "Label height"),
            ("label_text_size", "Label text size"),
        ):
            if name in ("question_box_size", "sheet_title_size"):
                page = QWidget()
                form = form_layout()
                page.setLayout(form)
                pages.addTab(page, "Layout" if name == "question_box_size" else "Text and labels")
            control = QSpinBox()
            control.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
            control.setObjectName(name)
            control.setRange(*tracker_appearance_bounds(name))
            control.setSuffix(" px")
            self.controls[name] = control
            if name == "question_box_height":
                control.setSpecialValueText("Square")
            slider = QSlider(Qt.Orientation.Horizontal)
            slider.setAccessibleName(label)
            slider.setRange(control.minimum(), control.maximum())
            slider.setMinimumWidth(120)
            slider.valueChanged.connect(control.setValue)
            control.valueChanged.connect(slider.setValue)
            control.valueChanged.connect(self._changed)
            control.setAccessibleName(label)
            self.sliders[name] = slider
            row = QHBoxLayout()
            row.addWidget(slider, 1)
            row.addWidget(control)
            form.addRow(label, row)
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
            lambda: self._choose_preset(self.preset.findText("Default"))
        )
        primary(self.buttons.button(QDialogButtonBox.StandardButton.Ok))
        layout.addWidget(divider())
        layout.addWidget(hint("Preview changes on the tracker. Apply saves for all modules. Cancel restores the last saved settings."))
        layout.addWidget(self.buttons)
        self.saved = load_tracker_appearance(settings)
        self._populate(self.saved)

    def _choose_preset(self, index):
        preset = PRESETS.get(self.preset.itemText(index))
        if preset:
            self._populate(preset)
            self.preview_timer.start(0)

    def _changed(self):
        if not self._populating:
            self.preset.setCurrentText("Custom")
            self.preview_timer.start(90)

    def reject(self):
        self.preview_timer.stop()
        self.appearance_previewed.emit(self.saved)
        super().reject()

    def _populate(self, appearance: TrackerAppearance) -> None:
        self._populating = True
        for name, control in self.controls.items():
            control.setValue(getattr(appearance, name))
        self._set_label_colour(appearance.label_text_colour)

        self.preset.setCurrentText(next((k for k, v in PRESETS.items() if v == appearance), "Custom"))
        self._populating = False

    def _values(self):
        return TrackerAppearance(
            **{name: control.value() for name, control in self.controls.items()},
            label_text_colour=self.label_colour_button.property("colour"),
        )

    def apply(self) -> None:
        self.preview_timer.stop()
        save_tracker_appearance(self._values(), self._settings)
        appearance = load_tracker_appearance(self._settings)
        self._populate(appearance)
        self.saved = appearance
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
            self._changed()
