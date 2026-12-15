import pytest
from PySide6.QtCore import Qt
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView

from question_tracker.domain.library import DocumentType, FileRole
from question_tracker.ui.question_editor import QuestionEditorDialog


@pytest.fixture
def linked_sheet(library_service, pdf_factory, tmp_path):
    library_service.create_year("Year 1")
    library_service.create_module("Year 1", "Algebra")
    pdf = pdf_factory(tmp_path / "Questions.pdf", ("Vectors", "Matrices", "Bases"))
    main = library_service.import_pdf(pdf, "Year 1", "Algebra", DocumentType.PROBLEM_SHEET)
    sheet, = library_service.question_sets_for_file(main.id, FileRole.MAIN)
    return sheet, main


def test_preview_navigation_search_and_close(qtbot, tracking_service, library_service, linked_sheet):
    sheet, main = linked_sheet
    tracking_service.create_question(sheet.id, "1")
    tracking_service.finish_question_set_setup(sheet.id)
    dialog = QuestionEditorDialog(tracking_service, sheet.id, library_service=library_service)
    qtbot.addWidget(dialog)
    dialog.resize(1250, 690)
    dialog.show()
    pane = dialog.pdf_preview
    qtbot.waitUntil(lambda: pane.document.status() == QPdfDocument.Status.Ready)
    assert pane.current_file_id == main.id
    assert pane.pdf_view.zoomMode() == QPdfView.ZoomMode.FitToWidth
    assert pane.document.pageCount() == 3
    assert not pane.back_button.isVisible()
    qtbot.waitExposed(dialog)
    pane.next_page_button.click()
    assert pane.page_spin.value() == 2
    dialog.preview_toggle.click()
    assert not pane.isVisible()
    dialog.preview_toggle.click()
    qtbot.waitExposed(pane)
    assert pane.page_spin.value() == 2
    pane.zoom_in_button.click()
    assert pane.pdf_view.zoomMode() == QPdfView.ZoomMode.Custom
    pane.show_find()
    pane.search_edit.setText("Matrices")
    qtbot.keyClick(pane.search_edit, Qt.Key.Key_Return)
    assert dialog.isVisible()
    qtbot.keyClick(pane.search_edit, Qt.Key.Key_Escape)
    assert not pane.search_panel.isVisible()
    assert dialog.isVisible()
    dialog.close_button.click()
    assert pane.document.status() == QPdfDocument.Status.Null


@pytest.mark.parametrize("missing", [True, False])
def test_unavailable_preview_keeps_setup_usable(
    qtbot, tracking_service, library_service, linked_sheet, missing
):
    sheet, main = linked_sheet
    path = library_service.path_for_file(main.id)
    if missing:
        path.rename(path.with_suffix(".moved"))
    else:
        path.write_bytes(b"unreadable")
    dialog = QuestionEditorDialog(tracking_service, sheet.id, library_service=library_service)
    qtbot.addWidget(dialog)
    dialog.show()
    pane = dialog.pdf_preview
    assert pane.document_state_label.isVisible()
    assert not pane.replace_button.isVisible()
    assert not pane.find_button.isEnabled()
    assert dialog.quick_builder_button.isEnabled()
    dialog.general_note_edit.setPlainText("Setup in progress")
    assert tracking_service.get_question_set(sheet.id).general_note == "Setup in progress"
    dialog.reject()


def test_unlinked_setup_has_no_empty_pane(qtbot, tracking_service, library_service):
    sheet = tracking_service.create_question_set("problem_sheet", "Unlinked")
    dialog = QuestionEditorDialog(tracking_service, sheet.id, library_service=library_service)
    qtbot.addWidget(dialog)
    assert dialog.pdf_preview is None
