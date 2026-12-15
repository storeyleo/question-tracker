from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog, QHeaderView, QHBoxLayout, QMessageBox, QPushButton, QSpinBox,
    QTreeWidget, QTreeWidgetItem, QWidget,
)

from question_tracker.application.tracking_service import TrackingError, TrackingService
from question_tracker.domain.questions import next_root_labels
from question_tracker.ui.dialogs import dialog_layout, divider, form_layout, hint, primary


class QuickBuilderDialog(QDialog):
    """Numeric input for appending ordinary three-level question hierarchies."""

    def __init__(
        self, service: TrackingService, question_set_id: str, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.question_set_id = question_set_id
        self.setWindowTitle("Quick question builder")
        self.resize(500, 490)
        roots, parts, subparts = service.question_counters(question_set_id)
        self.roots = next_root_labels(service.list_questions(question_set_id), 100, roots)
        self.parts = parts.available(26)
        self.subparts = subparts.available(20)
        self.main_count = QSpinBox()
        self.main_count.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
        self.main_count.setRange(int(bool(self.roots)), len(self.roots))
        self.main_count.setObjectName("mainQuestionCount")
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Question", "Subquestions"])
        self.tree.header().setStretchLastSection(False)
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.setColumnWidth(1, 135)
        self.child_counts: list[QSpinBox] = []
        self.grandchild_counts: list[list[QSpinBox]] = []
        form = form_layout()
        form.addRow("Main questions", self.main_count)
        self.build_button = QPushButton("Add questions")
        primary(self.build_button)
        self.build_button.clicked.connect(self._build)
        close = QPushButton("Cancel")
        close.clicked.connect(self.reject)
        layout = dialog_layout(self, "Quick builder",
            "Add new questions using this sheet's counters. Existing questions stay in place.")
        layout.addLayout(form)
        layout.addWidget(self.tree, 1)
        layout.addWidget(divider())
        self.summary = hint("")
        footer = QHBoxLayout()
        footer.addWidget(self.summary, 1)
        footer.addWidget(close)
        footer.addWidget(self.build_button)
        layout.addLayout(footer)
        self.main_count.setValue(6)
        self.main_count.valueChanged.connect(self._resize_roots)
        self._resize_roots(self.main_count.value())
        if not self.roots:
            self.build_button.setEnabled(False)
            self.summary.setText("Extend the list in Counters.")

    def _resize_roots(self, count: int) -> None:
        while len(self.child_counts) > count:
            self.tree.takeTopLevelItem(len(self.child_counts) - 1)
            self.child_counts.pop()
            self.grandchild_counts.pop()
        while len(self.child_counts) < count:
            index = len(self.child_counts)
            item = QTreeWidgetItem([f"Question {self.roots[index]}"])
            self.tree.addTopLevelItem(item)
            spin = QSpinBox()
            spin.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
            spin.setRange(0, len(self.parts))
            self.tree.setItemWidget(item, 1, spin)
            self.child_counts.append(spin)
            self.grandchild_counts.append([])
            spin.valueChanged.connect(
                lambda value, root_index=index: self._resize_children(root_index, value)
            )

        self._update_summary()

    def _resize_children(self, root_index: int, count: int) -> None:
        item = self.tree.topLevelItem(root_index)
        spins = self.grandchild_counts[root_index]
        while len(spins) > count:
            item.takeChild(len(spins) - 1)
            spins.pop()
        while len(spins) < count:
            child = QTreeWidgetItem([f"Part {self.parts[len(spins)]}"])
            item.addChild(child)
            spin = QSpinBox()
            spin.setButtonSymbols(QSpinBox.ButtonSymbols.PlusMinus)
            spin.setRange(0, len(self.subparts))
            spin.valueChanged.connect(
                lambda n, child=child, part=self.parts[len(spins)]: self._show_subparts(child, part, n)
            )
            spins.append(spin)
            self.tree.setItemWidget(child, 1, spin)
        item.setExpanded(True)
        self._update_summary()

    def _show_subparts(self, child, part, count):
        values = ", ".join(self.subparts[:count])
        text = f"Part {part}" + (f"   {values}" if values else "")
        child.setText(0, text)
        child.setToolTip(0, text)
        self._update_summary()

    def _update_summary(self):
        count = sum(sum(max(1, part.value()) for part in row) or 1 for row in self.grandchild_counts)
        self.summary.setText(f"{count} markable question" + ("" if count == 1 else "s"))

    def _build(self) -> None:
        counts = tuple(tuple(spin.value() for spin in row) for row in self.grandchild_counts)
        try:
            self.service.append_question_structure(self.question_set_id, counts)
        except TrackingError as error:
            QMessageBox.warning(self, "Cannot build questions", str(error))
            return
        self.accept()
