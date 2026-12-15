"""Phase 5 interaction checks using isolated libraries."""
import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

from question_tracker.app import MainWindow
from question_tracker.domain.library import DocumentType
from question_tracker.domain.tracking import QuestionSetKind
from question_tracker.ui.backup_dialog import BackupDialog
from question_tracker.ui.import_dialog import ImportPdfDialog
from question_tracker.ui.question_editor import QuestionEditorDialog
from question_tracker.ui.quick_builder import QuickBuilderDialog


def test_single_label_list_keeps_edit_selection_separate_from_assignment(qtbot, tracking_service):
    service = tracking_service
    sheet = service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Sheet")
    first = service.create_topic(sheet.id, "Bases")
    second = service.create_topic(sheet.id, "Subspaces")
    dialog = QuestionEditorDialog(service, sheet.id)
    qtbot.addWidget(dialog)
    dialog.show()
    assert dialog.topic_list is dialog.assignment_list
    dialog.topic_list.setCurrentRow(1)
    assert dialog.rename_topic_button.isEnabled()
    assert not dialog.topic_list.item(1).flags() & Qt.ItemFlag.ItemIsUserCheckable
    question = service.create_question(sheet.id, "1")
    service.assign_topic(question.id, first.id)
    dialog._refresh_questions()
    assert dialog.topic_list.currentRow() == 1
    assert dialog.topic_list.item(0).checkState() == Qt.CheckState.Checked
    assert service.topic_ids_for_question(question.id) == (first.id,)
    qtbot.keyClick(dialog.topic_list, Qt.Key.Key_Space)
    assert service.topic_ids_for_question(question.id) == (first.id, second.id)
    assert dialog.topic_list.item(0).checkState() == Qt.CheckState.Checked
    dialog.topic_up_button.click()
    assert dialog.topic_list.currentRow() == 0
    assert dialog.topic_list.item(0).text() == "Subspaces"
    assert dialog.topic_list.item(0).checkState() == Qt.CheckState.Checked


def test_builder_counts_only_markable_questions_and_cancel_writes_nothing(qtbot, tracking_service):
    sheet = tracking_service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Sheet")
    builder = QuickBuilderDialog(tracking_service, sheet.id)
    qtbot.addWidget(builder)
    builder.main_count.setValue(2)
    builder.child_counts[0].setValue(2)
    builder.grandchild_counts[0][0].setValue(3)
    assert builder.summary.text() == "5 markable questions"
    builder.child_counts[0].setValue(0)
    assert builder.summary.text() == "2 markable questions"
    builder.main_count.setValue(1)
    assert builder.summary.text() == "1 markable question"
    builder.reject()
    assert not tracking_service.list_questions(sheet.id)


def test_import_preview_follows_year_module_and_filename(qtbot, library_service, pdf_factory, tmp_path):
    for year, module in (("Year 1", "Vectors"), ("Year 2", "Topology")):
        library_service.create_year(year)
        library_service.create_module(year, module)
    dialog = ImportPdfDialog(library_service, DocumentType.PAST_PAPER)
    qtbot.addWidget(dialog)
    assert not dialog.import_button.isEnabled()
    dialog.set_source_path(pdf_factory(tmp_path / "test.pdf"))
    assert dialog.import_button.isEnabled()
    assert "Vectors" in dialog.destination.text()
    dialog.year_combo.setCurrentText("Year 2")
    dialog.destination_name_edit.setText("Paper A.pdf")
    assert all(part in dialog.destination.text() for part in ("Year 2", "Topology", "Past Papers", "Paper A.pdf"))
    dialog.destination_name_edit.clear()
    assert not dialog.import_button.isEnabled()
    assert not library_service.list_files()


@pytest.mark.parametrize("command", ("export_database_action", "export_bundle_action", "import_bundle_action", None))
def test_backup_chooser_routes_to_existing_file_pickers(
    qtbot, tracking_service, library_service, application_paths, monkeypatch, command,
):
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    calls = []

    def choose(dialog):
        assert dialog.location.isReadOnly()
        assert dialog.location.text() == str(application_paths.backups_dir)
        if command is None:
            dialog.reject()
        else:
            action = getattr(window, command)
            button = next(b for b in dialog.findChildren(QPushButton) if b.text() == action.text())
            button.click()
        return dialog.result()

    def picker(parent, title, directory, pattern):
        calls.append((title, pattern))
        return "", ""

    monkeypatch.setattr(BackupDialog, "exec", choose)
    monkeypatch.setattr(QFileDialog, "getSaveFileName", picker)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", picker)
    assert window.backup_action in window.file_menu.actions()
    window.backup_action.trigger()
    if command is None:
        assert not calls
    else:
        assert len(calls) == 1
        title, pattern = calls[0]
        assert title.lower().startswith(command.split("_")[0])
        assert ("*.sqlite3" if command == "export_database_action" else "*.zip") in pattern


def test_editor_deletion_defaults_to_cancel(qtbot, tracking_service, monkeypatch):
    sheet = tracking_service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Sheet")
    question = tracking_service.create_question(sheet.id, "1")
    dialog = QuestionEditorDialog(tracking_service, sheet.id)
    qtbot.addWidget(dialog)
    prompts = []

    def cancel(parent, title, text, buttons, default):
        prompts.append(default)
        return default

    monkeypatch.setattr(QMessageBox, "question", cancel)
    dialog.delete_button.click()
    dialog.reset_attempts_action.trigger()
    assert prompts == [QMessageBox.StandardButton.Cancel] * 2
    assert tracking_service.get_question(question.id) == question
