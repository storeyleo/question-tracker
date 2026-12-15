import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

from question_tracker.app import MainWindow
from question_tracker.application.library_service import AssociationError
from question_tracker.application.solution_links import SolutionLinks
from question_tracker.domain.library import DocumentType, FileRole
from question_tracker.ui.import_dialog import ImportPdfDialog
from question_tracker.ui.reference_dialog import LinkPdfsDialog


@pytest.fixture
def add(library_service, pdf_factory, tmp_path):
    library_service.create_year("Year 3")
    for module in ("Physics", "Maths"):
        library_service.create_module("Year 3", module)

    def create(name, kind=DocumentType.PROBLEM_SHEET, module="Physics"):
        file = library_service.import_pdf(pdf_factory(tmp_path / name), "Year 3", module, kind)
        if kind == DocumentType.SOLUTION:
            return file.id
        return library_service.question_sets_for_file(file.id, FileRole.MAIN)[0].id

    return create


def test_candidates_respect_ambiguity_modules_and_existing_links(add, library_service):
    sheet = add("Example Sheet 2.pdf")
    paper = add("2024 Paper.pdf", DocumentType.PAST_PAPER)
    solution = add("PS02_sol.pdf", DocumentType.SOLUTION)
    scheme = add("2024 Mark Scheme.pdf", DocumentType.SOLUTION)
    add("Solutions 2.pdf", DocumentType.SOLUTION, "Maths")
    assert SolutionLinks(library_service).suggestions == {sheet: solution, paper: scheme}
    add("Solutions 2.pdf", DocumentType.SOLUTION)
    assert SolutionLinks(library_service).suggestions == {paper: scheme}
    library_service.associate_reference(sheet, scheme)
    assert not SolutionLinks(library_service).suggestions


def test_confirmation_and_default_exclusivity(qtbot, add, library_service):
    sheet, other = add("Sheet 1.pdf"), add("Sheet 2.pdf")
    solution = add("Sheet 1 Solutions.pdf", DocumentType.SOLUTION)
    links = SolutionLinks(library_service)
    dialog = LinkPdfsDialog(links)
    qtbot.addWidget(dialog)
    assert dialog.rows[sheet][2].text() == "Suggested"
    dialog.reject()
    assert not library_service.linked_sheet_ids()
    with pytest.raises(AssociationError):
        links.apply([(sheet, solution), (other, solution)])
    assert not library_service.linked_sheet_ids()
    dialog = LinkPdfsDialog(links)
    qtbot.addWidget(dialog)
    dialog.multiple.setChecked(True)
    dialog.rows[other][1].setCurrentIndex(1)
    dialog._save()
    assert library_service.linked_sheet_ids() == {sheet, other}


def test_batch_import_one_prompt(qtbot, monkeypatch, add, tracking_service, library_service,
                                 application_paths, tmp_path, pdf_factory):
    sheets = [add(f"Sheet {i}.pdf") for i in (1, 2)]
    paths = [str(pdf_factory(tmp_path / f"Solutions {i}.pdf")) for i in (1, 2)]
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    prompts = []
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *a: (paths, ""))

    def choose(dialog):
        dialog.module_combo.setCurrentText("Physics")
        dialog._browse_source()
        dialog._import()
        return dialog.result()

    def confirm(dialog):
        prompts.append(set(dialog.rows))
        assert not library_service.linked_sheet_ids()
        dialog.rows[sheets[1]][0].setCheckState(Qt.CheckState.Unchecked)
        dialog._save()
        return dialog.result()

    monkeypatch.setattr(ImportPdfDialog, "exec", choose)
    monkeypatch.setattr(LinkPdfsDialog, "exec", confirm)
    window.home.import_actions[DocumentType.SOLUTION].trigger()
    assert prompts == [set(sheets)]
    assert library_service.linked_sheet_ids() == {sheets[0]}


def test_library_drop_and_tracker_icon(qtbot, monkeypatch, add, library_service, tracking_service,
                                       application_paths):
    sheet = add("Tasks.pdf")
    tracking_service.create_question(sheet, "1")
    tracking_service.finish_question_set_setup(sheet)
    solution = add("Key.pdf", DocumentType.SOLUTION)
    main = library_service.files_for_question_set(sheet, FileRole.MAIN)[0]
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show_tracker(sheet)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    window.home.library_browser.link_requested.emit(solution, main.id)
    assert not library_service.linked_sheet_ids()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    window.home.library_browser.link_requested.emit(solution, main.id)
    assert library_service.linked_sheet_ids() == {sheet}
    assert window.centralWidget().findChild(QPushButton, f"sheetLinks-{sheet}")
    assert library_service.path_for_file(solution).is_file()
