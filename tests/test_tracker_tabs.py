import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QInputDialog, QMenu, QPushButton

from question_tracker.application.tracker_tabs import TrackerTabs
from question_tracker.domain.library import DocumentType, LibraryModule
from question_tracker.domain.tracking import AttemptStatus
from question_tracker.ui.tracker import TrackerScreen
from question_tracker.ui.tracker_columns import Divider, TabHeading


@pytest.fixture
def module_sheets(library_service, tracking_service, pdf_factory, tmp_path):
    library_service.create_year("Year 1")
    library_service.create_module("Year 1", "Algebra")
    for name, kind in (("Sheet.pdf", DocumentType.PROBLEM_SHEET), ("Exam.pdf", DocumentType.PAST_PAPER)):
        library_service.import_pdf(pdf_factory(tmp_path / name), "Year 1", "Algebra", kind)
    sheets = library_service.question_sets_for_module("Year 1", "Algebra")
    for sheet in sheets:
        tracking_service.append_question_structure(sheet.id, ((0,) * 16, (4, 3)))
        tracking_service.finish_question_set_setup(sheet.id)
    return sheets


def test_module_layout_round_trip_and_removal(module_sheets, tracking_service):
    sheet, paper = module_sheets
    db = tracking_service.database
    module = LibraryModule("Year 1", "Algebra")
    layout = TrackerTabs(db, module)
    assert layout.target(sheet) == "examples"
    assert layout.target(paper) == "papers"
    key = layout.name_tab("Week 1")
    layout.name_tab("Revision", key)
    with pytest.raises(ValueError):
        layout.name_tab(" revision ")
    layout.move(key, 0)
    layout.resize(key, 22)
    layout.assign(sheet.id, key)
    layout = TrackerTabs(db, module)
    assert (layout.tabs[0].name, layout.tabs[0].boxes) == ("Revision", 22)
    assert layout.target(sheet) == key
    assert len(TrackerTabs(db, LibraryModule("Year 2", "Algebra")).tabs) == 3
    for source in (key, "papers", "examples"):
        layout.remove(source, "assessed")
    layout = TrackerTabs(db, module)
    assert layout.target(sheet) == layout.target(paper) == "assessed"
    with pytest.raises(ValueError):
        layout.remove("assessed", "assessed")
    assert len(tracking_service.leaf_questions(sheet.id)) == 23


@pytest.fixture
def screen(qtbot, module_sheets, tracking_service, library_service):
    screen = TrackerScreen(tracking_service, library_service, QUndoStack(),
                           initial_question_set_id=module_sheets[0].id)
    qtbot.addWidget(screen)
    screen.resize(800, 300)
    screen.show()
    qtbot.waitUntil(lambda: screen.tracker_scroll.horizontalScrollBar().maximum() > 0)
    return screen


def test_drag_width_rewrap_and_reorder(screen, qtbot):
    board = screen.column_board
    cells = [screen.question_cells[c.question.id] for c in screen.snapshot.columns]
    assert cells[0].y() == cells[14].y() < cells[15].y()
    screen.select_question(cells[2].column.question.id)
    screen.select_question(cells[16].column.question.id, modifiers=Qt.KeyboardModifier.ShiftModifier)
    divider = board.findChildren(Divider)[0]
    origin = divider.rect().center()
    release = divider.mapToGlobal(origin) - QPoint(13 * board.pitch, 0)
    qtbot.mousePress(divider, Qt.MouseButton.LeftButton, pos=origin)
    qtbot.mouseMove(divider, pos=origin - QPoint(13 * board.pitch, 0))
    qtbot.waitUntil(lambda: board.counts["examples"] == 4)
    qtbot.mouseRelease(divider, Qt.MouseButton.LeftButton, pos=divider.mapFromGlobal(release))
    assert board.counts["examples"] == 4
    assert board.counts["assessed"] == 15
    cells = [screen.question_cells[c.question.id] for c in screen.snapshot.columns]
    assert all(cell.is_selected == (2 <= i <= 16) for i, cell in enumerate(cells))
    assert cells[0].y() == cells[3].y() < cells[4].y()
    assert cells[16].y() == cells[19].y() < cells[20].y()
    first, second, _ = board.findChildren(TabHeading)
    qtbot.mousePress(first, Qt.MouseButton.LeftButton)
    qtbot.mouseRelease(first, Qt.MouseButton.LeftButton, pos=first.mapFromGlobal(
        second.mapToGlobal(second.rect().center())))
    assert screen.tab_layout.tabs[1].id == "examples"
    assert screen.tab_layout.tabs[1].boxes == 4
    screen.column_board.reset_width("examples")
    assert screen.column_board.counts["examples"] == 15


def test_move_from_title_and_delete_with_history(screen, monkeypatch):
    sheet = screen.snapshot.question_set
    selected = screen.selected_question_id
    screen.mark_selected(AttemptStatus.CORRECT)
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **kw: ("Custom", True))
    menu = screen.tabs_button.menu()
    menu.aboutToShow.emit()
    menu.actions()[0].trigger()
    key = screen.tab_layout.tabs[-1].id
    title = screen.findChild(QPushButton, f"questionSetHeading-{sheet.id}")
    title.findChild(QMenu).actions()[-1].trigger()
    assert screen.tab_layout.target(sheet) == key
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: ("Assessed sheets", True))
    screen.column_board.remove(screen.tab_layout.tabs[-1])
    assert screen.tab_layout.target(sheet) == "assessed"
    assert screen.selected_question_id == selected
    assert screen.question_cells[selected].column.attempts
    assert screen.service.get_question_set(sheet.id) == sheet


def test_independent_and_synchronised_scrolling(screen, qtbot):
    board = screen.column_board
    for key in ("examples", "papers"):
        board.reflow(key, 4)
    a, b = [board.scrolls[k].verticalScrollBar() for k in ("examples", "papers")]
    qtbot.waitUntil(lambda: min(a.maximum(), b.maximum()) > 0)
    toolbar = screen.toolbar.pos()
    header = board.findChild(TabHeading)
    position = header.pos()
    a.setValue(a.maximum())
    assert b.value() == 0
    board.toggle_sync(True)
    assert b.value() == b.maximum()
    b.setValue(0)
    assert a.value() == 0
    assert header.pos() == position and screen.toolbar.pos() == toolbar
    screen.select_question(screen.module_snapshot.columns[-1].question.id, reveal=True)
    assert screen.tracker_scroll.horizontalScrollBar().value() > 0


def test_autofit_resizes_and_restores_manual_widths(qtbot, screen):
    board = screen.column_board
    scroll = screen.tracker_scroll
    key = "ui/v1/tracker/autofit"
    screen.autofit_button.click()
    qtbot.waitUntil(lambda: scroll.horizontalScrollBar().maximum() == 0)
    assert screen.preferences.settings.value(key, False, type=bool)
    assert board.counts["examples"] > board.counts["assessed"]
    original = board.counts["examples"]
    screen.resize(1150, 440)
    qtbot.waitUntil(lambda: board.counts["examples"] > original)
    qtbot.waitUntil(lambda: sum(c.width() + 9 for c in board.columns.values()) == scroll.viewport().width())
    screen.resize(820, 420)
    qtbot.waitUntil(lambda: scroll.horizontalScrollBar().maximum() == 0)
    screen.refresh_current()
    assert screen.autofit_button.isChecked()
    assert all(t.boxes == 15 for t in screen.tab_layout.tabs)
    screen.autofit_button.click()
    assert set(screen.column_board.counts.values()) == {15}


def test_autofit_respects_subparts_and_disables_on_drag(qtbot, screen):
    screen.autofit_button.click()
    from question_tracker.application.tracker_appearance import TrackerAppearance
    screen._apply_appearance(TrackerAppearance(question_box_size=80))
    screen.change_zoom(100)
    board = screen.column_board
    assert board.counts["examples"] >= 4
    assert board.counts["papers"] >= 4
    qtbot.waitUntil(lambda: screen.tracker_scroll.horizontalScrollBar().maximum() > 0)
    divider = board.findChildren(Divider)[0]
    origin = divider.rect().center()
    target = divider.mapToGlobal(origin) + QPoint(board.pitch, 0)
    old = board.counts["examples"]
    qtbot.mousePress(divider, Qt.MouseButton.LeftButton, pos=origin)
    qtbot.mouseRelease(divider, Qt.MouseButton.LeftButton, pos=divider.mapFromGlobal(target))
    assert not screen.autofit_button.isChecked()
    assert board.model.tabs[0].boxes == old + 1
    assert not screen.preferences.settings.value("ui/v1/tracker/autofit", True, type=bool)
