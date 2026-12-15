"""Per-sheet question, part and subpart numbering."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSizePolicy,
)

from question_tracker.application.tracking_service import TrackingError
from question_tracker.domain.questions import QuestionCounter, next_root_labels
from question_tracker.ui.shell import NameLabel
from question_tracker.ui.dialogs import dialog_layout, divider, heading, hint, primary


LEVELS = ("Question", "Part", "Subpart")
OPTIONS = (
    ("Numbers", "numbers"), ("Letters (a, b, c)", "letters"),
    ("Letters (A, B, C)", "LETTERS"), ("Roman (i, ii, iii)", "roman"),
    ("Roman (I, II, III)", "ROMAN"), ("Custom", "custom"),
)


class CounterDialog(QDialog):
    def __init__(self, service, sheet_id, parent=None):
        super().__init__(parent)
        self.service = service
        self.sheet_id = sheet_id
        self.questions = service.list_questions(sheet_id)
        self.setWindowTitle("Question counters")
        layout = dialog_layout(self, "Counters",
            "Choose how this sheet names new questions. Parts and subparts restart under each parent.")
        grid = QGridLayout()
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(8)
        grid.setColumnStretch(2, 1)
        layout.addLayout(grid)
        self.kinds, self.inputs, self.previews, self.renumber = [], [], [], []
        for col, title in enumerate(("Level", "Counter", "Preview")):
            grid.addWidget(heading(title), 0, col)
        if self.questions:
            grid.addWidget(heading("Renumber existing"), 0, 3)
        for level, counter in enumerate(service.question_counters(sheet_id)):
            row = 2 * level + 1
            name = LEVELS[level]
            grid.addWidget(QLabel(name), row, 0)
            combo = QComboBox()
            combo.setAccessibleName(f"{name} counter")
            for title, key in OPTIONS:
                combo.addItem(title, key)
            combo.setCurrentIndex(combo.findData(counter.kind))
            grid.addWidget(combo, row, 1)
            self.kinds.append(combo)
            preview = NameLabel()
            preview.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            preview.setTextFormat(Qt.TextFormat.PlainText)
            preview.setMinimumWidth(105)
            grid.addWidget(preview, row, 2)
            self.previews.append(preview)
            checkbox = QCheckBox()
            checkbox.setAccessibleName(f"Renumber existing {name.lower()}s")
            grid.addWidget(checkbox, row, 3, Qt.AlignmentFlag.AlignCenter)
            checkbox.setVisible(bool(self.questions))
            self.renumber.append(checkbox)
            custom = QLineEdit(", ".join(counter.values))
            custom.setAccessibleName(f"Custom {name.lower()} sequence")
            custom.setPlaceholderText("Separate entries with commas, e.g. Intro, A, B, C")
            grid.addWidget(custom, row + 1, 1, 1, 3)
            self.inputs.append(custom)
            combo.currentIndexChanged.connect(self._preview)
            checkbox.toggled.connect(self._preview)
            custom.textChanged.connect(self._preview)
        layout.addWidget(divider())
        self.message = hint("")
        layout.addWidget(self.message)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save_button = QPushButton("Save")
        primary(self.save_button)
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)
        self._preview()
        self.resize(600 if self.questions else 510, self.sizeHint().height())

    def _counter(self, level):
        kind = self.kinds[level].currentData()
        if kind == "custom":
            values = tuple(v.strip() for v in self.inputs[level].text().split(","))
            return QuestionCounter(kind, values)
        return QuestionCounter(kind)

    def _preview(self):
        error = ""
        for level, preview in enumerate(self.previews):
            self.inputs[level].setVisible(self.kinds[level].currentData() == "custom")
            try:
                counter = self._counter(level)
            except ValueError as exc:
                error = error or f"{LEVELS[level]} \u2014 {exc}"
                preview.set_name("")
                preview.setToolTip("")
                continue
            labels = (next_root_labels(self.questions, 3, counter)
                      if level == 0 and not self.renumber[0].isChecked()
                      else counter.available(3))
            text = ", ".join(labels) or "List exhausted"
            preview.setToolTip(text)
            preview.set_name(text)
        self.save_button.setEnabled(not error)
        if any(box.isChecked() for box in self.renumber):
            message = "Renumbering replaces manual names on the ticked levels. Attempts and notes stay attached."
        elif self.questions:
            message = "Leave the boxes unticked to keep all existing names."
        else:
            message = "Custom lists stop at the last entry. You can extend them later."
        self.message.setText(error or message)

    def _save(self):
        levels = tuple(i for i, box in enumerate(self.renumber) if box.isChecked())
        if levels:
            reply = QMessageBox.question(
                self, "Renumber existing questions?",
                "Replace the existing names in display order for these levels?\n\n"
                + ", ".join(LEVELS[i] for i in levels),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
        try:
            self.service.set_question_counters(
                self.sheet_id, tuple(self._counter(i) for i in range(3)), renumber_levels=levels
            )
        except TrackingError as exc:
            self.message.setText(str(exc))
            return
        self.accept()
