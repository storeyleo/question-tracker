from PySide6.QtCore import QSize
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QMessageBox

from question_tracker.ui import pdf_rotation
from question_tracker.ui.pdf_pane import PdfPane


def test_rotation_is_view_only_and_keeps_page_zoom_and_search(
    qtbot, application_paths, library_service, pdf_factory, monkeypatch
):
    pdf = pdf_factory(
        application_paths.managed_library_root / "Year" / "Algebra" / "Problem Sheets" / "Sheet.pdf",
        ("first page", "second needle", "last page"),
    )
    source = pdf.read_bytes()
    library_service.refresh()
    file_id = library_service.list_files()[0].id
    pane = PdfPane(library_service, "left")
    qtbot.addWidget(pane)
    pane.resize(760, 450)
    pane.show()
    assert pane.open_managed_file(file_id)
    pane.zoom_in()
    pane.jump_to_page(2)
    pane.search_edit.setText("needle")
    qtbot.waitUntil(lambda: pane.search_model.count() == 1)
    assert pane.current_page == 1
    size = pane.document.pagePointSize(0)
    zoom = pane.pdf_view.zoomFactor()
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *args: warnings.append(args[-1]))

    for degrees in (90, 180, 270, 0, 90):
        pane.rotate_action.trigger()
        assert warnings == []
        assert pane.rotation.degrees == degrees
        assert pane.document.status() == QPdfDocument.Status.Ready
        assert pane.document.pagePointSize(0) == (size.transposed() if degrees % 180 else size)
        qtbot.waitUntil(lambda: pane.search_model.count() == 1)
        assert pane.current_page == 1
        assert pane.page_spin.value() == 2
        assert pane.pdf_view.zoomFactor() == zoom
        assert pane.search_edit.text() == "needle"
        assert not pane.document.render(1, QSize(100, 120)).isNull()
        assert pdf.read_bytes() == source

    def reject_copy(*args):
        raise ValueError("Cannot rewrite this PDF")

    monkeypatch.setattr(pdf_rotation, "_rotated_copy", reject_copy)
    pane.rotate_action.trigger()
    assert len(warnings) == 1
    assert pane.current_page == 1
    assert pane.document.pagePointSize(1) == size.transposed()
    assert pane.rotation.degrees == 90
    pane.show_files()
    assert pane.rotation.degrees == 0
    assert pane.open_managed_file(file_id)
    assert pane.document.pagePointSize(1) == size
    assert pdf.read_bytes() == source
