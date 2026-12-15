from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QHeaderView, QTableWidget, QTableWidgetItem, QComboBox, QDialog, QDialogButtonBox, QHBoxLayout,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton,
)

from question_tracker.application.library_service import LibraryError, LibraryService
from question_tracker.application.solution_links import SolutionLinks
from question_tracker.domain.library import DocumentType, FileAvailability, FileRole
from question_tracker.ui.dialogs import dialog_layout, divider, heading, hint


class ReferenceDialog(QDialog):
    """Edit associations only; removing a reference never deletes its PDF."""

    def __init__(self, service: LibraryService, question_set_id: str, parent=None):
        super().__init__(parent)
        self.service = service
        self.question_set_id = question_set_id
        self.setWindowTitle("Manage References")
        self.resize(650, 415)
        self.references = QListWidget()
        self.available = QComboBox()
        self.available.setAccessibleName("Available solutions")
        self.available.setPlaceholderText("No solutions available")
        self.available.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.available.currentTextChanged.connect(self.available.setToolTip)
        self.add_button = QPushButton("Link solution")
        self.remove_button = QPushButton("Unlink")
        self.up_button = QPushButton("Move up")
        self.down_button = QPushButton("Move down")
        self.add_button.clicked.connect(self._add)
        self.remove_button.clicked.connect(self._remove)
        self.up_button.clicked.connect(lambda: self._move(-1))
        self.down_button.clicked.connect(lambda: self._move(1))
        self.references.currentRowChanged.connect(self._update_actions)
        actions = QHBoxLayout()
        for button in (self.remove_button, self.up_button, self.down_button):
            actions.addWidget(button)
        actions.addStretch()
        add_row = QHBoxLayout()
        add_row.addWidget(self.available, 1)
        add_row.addWidget(self.add_button)
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.accept)
        layout = dialog_layout(self, "Linked solutions",
            "Changes save automatically. Unlinking a solution keeps its PDF and tracking data.")
        self.no_links = hint("No solutions linked yet.")
        layout.addWidget(self.no_links, 1)
        self.references.setAccessibleName("Linked solutions")
        layout.addWidget(self.references, 1)
        layout.addLayout(actions)
        layout.addWidget(divider())
        layout.addWidget(heading("Available solutions"))
        layout.addLayout(add_row)
        self.empty_hint = hint("Import another solution PDF from File to link it here.")
        layout.addWidget(self.empty_hint)
        layout.addWidget(close)
        self._refresh()

    @staticmethod
    def _label(file):
        suffix = " [Missing]" if file.availability is FileAvailability.MISSING else ""
        return file.relative_path.as_posix() + suffix

    def _refresh(self, selected_id=None):
        files = self.service.files_for_question_set(self.question_set_id, FileRole.REFERENCE)
        self.references.clear()
        for file in files:
            item = QListWidgetItem(self._label(file))
            item.setData(Qt.ItemDataRole.UserRole, file.id)
            item.setToolTip(item.text())
            self.references.addItem(item)
            if file.id == selected_id:
                self.references.setCurrentItem(item)
        associated = {file.id for file in files}
        self.available.clear()
        self.add_button.setText("Link another solution" if files else "Link solution")
        module = self.service.module_for_question_set(self.question_set_id)
        local = (module.year_name, module.module_name) if module else ()
        for file in sorted(self.service.list_files(), key=lambda f: f.relative_path.parts[:2] != local):
            if file.document_type is DocumentType.SOLUTION and file.id not in associated:
                self.available.addItem(self._label(file), file.id)
        self.no_links.setVisible(not files)
        self.references.setVisible(bool(files))
        available = self.available.count() > 0
        if available:
            self.available.setCurrentIndex(0)
        self.add_button.setEnabled(available)
        self.available.setEnabled(available)
        self.empty_hint.setVisible(not available)
        if self.references.count() and self.references.currentRow() < 0:
            self.references.setCurrentRow(0)
        self._update_actions()

    def _update_actions(self, *_):
        row = self.references.currentRow()
        self.remove_button.setEnabled(row >= 0)
        self.up_button.setEnabled(row > 0)
        self.down_button.setEnabled(0 <= row < self.references.count() - 1)

    def _apply(self, operation, selected_id=None):
        try:
            operation()
            self._refresh(selected_id)
        except LibraryError as error:
            QMessageBox.warning(self, "Manage References", str(error))

    def _add(self):
        file_id = self.available.currentData()
        if file_id is not None:
            if self.service.question_sets_for_file(file_id, FileRole.REFERENCE):
                if QMessageBox.question(self, "Share solution", "Link this solution to another sheet too?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel) != QMessageBox.StandardButton.Yes:
                    return
            self._apply(lambda: self.service.associate_reference(self.question_set_id, file_id), file_id)

    def _remove(self):
        item = self.references.currentItem()
        if item is not None:
            file_id = item.data(Qt.ItemDataRole.UserRole)
            self._apply(lambda: self.service.remove_reference(self.question_set_id, file_id))

    def _move(self, offset):
        item = self.references.currentItem()
        if item is not None:
            file_id = item.data(Qt.ItemDataRole.UserRole)
            index = self.references.currentRow() + offset
            self._apply(lambda: self.service.reorder_reference(self.question_set_id, file_id, index), file_id)


class LinkPdfsDialog(QDialog):
    """Stage filename suggestions and manual choices until explicit confirmation."""

    def __init__(self, links, parent=None, *, proposed=None):
        super().__init__(parent)
        self.links = links
        self.setWindowTitle("Link PDFs")
        self.resize(900, 510)
        layout = dialog_layout(self, "Link PDFs",
            "Review the selected matches before saving. Existing links are kept. "
            "Choose a different solution or untick a row to skip it.")
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Question PDF", "Solution PDF", "Status"])
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(38)
        layout.addWidget(self.table, 1)
        self.multiple = QCheckBox("Allow multiple solutions and shared PDFs")
        self.multiple.toggled.connect(self._update_options)
        layout.addWidget(self.multiple)
        self.rows = {}
        proposals = links.suggestions if proposed is None else proposed
        for sheet, file in sorted(links.main.items(), key=lambda pair: pair[1].relative_path.as_posix().casefold()):
            if proposed is not None and sheet not in proposals:
                continue
            row = self.table.rowCount()
            self.table.insertRow(row)
            path = file.relative_path
            item = QTableWidgetItem(" / ".join((*path.parts[:2], path.name)))
            item.setToolTip(path.as_posix())
            item.setCheckState(Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, item)
            combo = QComboBox()
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            existing = links.links.get(sheet, ())
            names = [links.solutions[k].relative_path.name for k in existing]
            combo.addItem(", ".join(names) or "Select solution…", None)
            local = file.relative_path.parts[:2]
            for key, solution in sorted(links.solutions.items(), key=lambda pair: pair[1].relative_path.parts[:2] != local):
                if key not in existing and solution.availability == FileAvailability.PRESENT:
                    path = solution.relative_path
                    combo.addItem(path.name if path.parts[:2] == local else path.as_posix(), key)
                    combo.setItemData(combo.count()-1, path.as_posix(), Qt.ItemDataRole.ToolTipRole)
            self.table.setCellWidget(row, 1, combo)
            status = QTableWidgetItem()
            self.table.setItem(row, 2, status)
            self.rows[sheet] = item, combo, status
            combo.currentIndexChanged.connect(lambda _, s=sheet: self._changed(s))
            if sheet in proposals:
                combo.setCurrentIndex(max(0, combo.findData(proposals[sheet])))
            self._changed(sheet)
        if not self.rows:
            layout.addWidget(hint("Import question sheets or past papers to link solutions."))
        self._update_options()
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Save).setText("Link selected")
        actions.accepted.connect(self._save)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)

    def _update_options(self):
        multiple = self.multiple.isChecked()
        for sheet, (item, combo, status) in self.rows.items():
            for i in range(1, combo.count()):
                combo.model().item(i).setEnabled(multiple or combo.itemData(i) not in self.links.used)
            combo.setEnabled(multiple or not self.links.links.get(sheet))
            if not multiple and (not combo.isEnabled() or combo.currentData() in self.links.used):
                combo.setCurrentIndex(0)

    def _changed(self, sheet):
        item, combo, status = self.rows[sheet]
        key = combo.currentData()
        item.setCheckState(Qt.CheckState.Checked if key else Qt.CheckState.Unchecked)
        combo.setToolTip(combo.currentData(Qt.ItemDataRole.ToolTipRole) or combo.currentText())
        if key:
            status.setText("Suggested" if self.links.suggestions.get(sheet) == key else "Selected")
        else:
            status.setText("Linked" if self.links.links.get(sheet) else "Unlinked")

    def _save(self):
        pairs = [(s, combo.currentData()) for s, (item, combo, _) in self.rows.items()
                 if item.checkState() == Qt.CheckState.Checked and combo.currentData()]
        if not pairs:
            self.reject()
            return
        try:
            self.links.apply(pairs, allow_multiple=self.multiple.isChecked())
        except LibraryError as error:
            QMessageBox.warning(self, "Link PDFs", str(error))
            return
        self.accept()
