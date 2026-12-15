from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QLabel, QPushButton

from question_tracker.application.tracker_appearance import DEFAULT_APPEARANCE
from question_tracker.application.tracker_view import ModuleTrackerSnapshot, build_tracker_snapshot
from question_tracker.domain.tracking import AttemptStatus, QuestionSetKind, SetupState
from question_tracker.ui import tracker


def test_section_progress_has_no_duplicate_actions_and_toolbar_actions_remain(
    qtbot, monkeypatch, tracking_service, library_service
):
    monkeypatch.setattr(tracker, "load_tracker_appearance", lambda: DEFAULT_APPEARANCE)
    sets = [tracking_service.create_question_set(
        QuestionSetKind.PROBLEM_SHEET, name, setup_state=SetupState.READY
    ) for name in ("Sheet One", "Sheet Two")]
    leaves = [tracking_service.create_question(item.id, "1") for item in sets]
    opened = []
    screen = tracker.TrackerScreen(
        tracking_service, library_service, QUndoStack(), initial_question_set_id=sets[0].id,
        on_open_marking=lambda *args: opened.append(args),
    )
    qtbot.addWidget(screen)

    def render():
        screen.module_snapshot = ModuleTrackerSnapshot(
            None, tuple(build_tracker_snapshot(tracking_service, item.id) for item in sets)
        )
        screen._render_snapshot(screen.module_snapshot)

    render()
    for item in sets:
        assert screen.findChild(QPushButton, f"questionSetHeading-{item.id}").text() == item.display_name
        assert screen.findChild(QLabel, f"questionSetProgress-{item.id}").toolTip() == "Attempted 0/1   Incomplete   Not Mastered"
    tracking_service.add_attempt(leaves[1].id, AttemptStatus.INCORRECT)
    render()
    assert screen.findChild(QLabel, f"questionSetProgress-{sets[1].id}").toolTip() == "Attempted 1/1   Complete   Not Mastered"
    tracking_service.add_attempt(leaves[1].id, AttemptStatus.CORRECT)
    render()
    assert screen.findChild(QLabel, f"questionSetProgress-{sets[1].id}").toolTip() == "Attempted 1/1   Complete   Mastered"
    for item in sets:
        assert screen.findChild(QPushButton, f"sectionEditQuestions-{item.id}") is None
        assert screen.findChild(QPushButton, f"sectionOpenMarking-{item.id}") is None
    screen.select_question(leaves[1].id)
    qtbot.mouseClick(screen.open_marking_button, Qt.MouseButton.LeftButton)
    assert opened == [(sets[1].id, leaves[1].id)]
    assert screen.edit_questions_button.isEnabled()
    # These are the original controls; shortcut and selected-question behaviour
    # continue to be exercised by the existing tracker UI tests.
    for name in ("undo_button", "redo_button", "bookmark_button", "note_button",
                 "zoom_out_button", "zoom_in_button", "appearance_button"):
        assert getattr(screen, name).parentWidget() is not None
    assert set(screen.status_buttons) == set(AttemptStatus)


def test_wrapping_preserves_families_and_splits_oversize_roots(tracking_service):
    from question_tracker.application.tracker_view import wrapped_question_rows

    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "Examples")
    service.append_question_structure(sheet.id, ((0, 0, 0), (0, 0), (3, 2)))
    snapshot = build_tracker_snapshot(service, sheet.id)
    assert wrapped_question_rows(snapshot, 5) == (range(5), range(5, 10))
    assert wrapped_question_rows(snapshot, 4) == (
        range(3), range(3, 5), range(5, 8), range(8, 10)
    )
    assert wrapped_question_rows(snapshot, 1) == tuple(range(i, i + 1) for i in range(10))


def test_reflow_clips_labels_and_keeps_selection_above_toolbar(
    qtbot, tracking_service, library_service, monkeypatch
):
    service = tracking_service
    monkeypatch.setattr(tracker, "load_tracker_appearance", lambda: DEFAULT_APPEARANCE)
    sheet = service.create_question_set("problem_sheet", "Wrapping")
    service.append_question_structure(sheet.id, ((0,) * 19,))
    service.finish_question_set_setup(sheet.id)
    leaves = service.leaf_questions(sheet.id)
    topic = service.create_topic(sheet.id, "Calculus")
    for leaf in leaves:
        service.assign_topic(leaf.id, topic.id)
    screen = tracker.TrackerScreen(
        service, library_service, QUndoStack(), initial_question_set_id=sheet.id
    )
    qtbot.addWidget(screen)
    screen.resize(1060, 330)
    screen.show()
    scroll = screen.tracker_scroll
    qtbot.waitUntil(lambda: len(scroll.widget().findChildren(tracker.TopicBandLabel)) == 1)
    screen.select_question(leaves[-1].id, reveal=True)
    screen.resize(610, 330)
    screen.change_zoom(50)
    qtbot.waitUntil(lambda: len(scroll.widget().findChildren(tracker.TopicBandLabel)) >= 2)

    def check_selection():
        cell = screen.question_cells[leaves[-1].id]
        top = cell.mapTo(screen, cell.rect().topLeft()).y()
        assert top >= scroll.y()
        assert top + cell.height() < screen.toolbar.y()
    qtbot.waitUntil(check_selection)
    grid = scroll.widget().layout()
    labels = scroll.widget().findChildren(tracker.TopicBandLabel)
    heads = scroll.widget().findChildren(QLabel, f"parentSpan-{screen.snapshot.parent_spans[0].question.id}")
    assert len(heads) == len(labels)
    runs = [grid.getItemPosition(grid.indexOf(label)) for label in labels]
    assert sum(n for _, _, _, n in runs) == len(leaves)
    assert all(x == 0 and n <= screen._capacity for _, x, _, n in runs)
    assert scroll.horizontalScrollBar().maximum() == 0
    assert screen.selected_question_id == leaves[-1].id
    assert scroll.verticalScrollBar().value() > 0
    toolbar_position = screen.toolbar.pos()
    scroll.verticalScrollBar().setValue(0)
    assert screen.toolbar.pos() == toolbar_position
    qtbot.keyClick(screen, Qt.Key.Key_Left)
    assert screen.selected_question_id == leaves[-2].id
    assert scroll.verticalScrollBar().value() > 0
    screen.bookmark_filter_combo.setCurrentIndex(1)
    assert not screen.toolbar.isVisible()
    assert not screen.question_cells
    screen.bookmark_filter_combo.setCurrentIndex(0)
    assert screen.toolbar.isVisible()


def test_click_selects_and_toolbar_history_retains_hidden_attempts(
    qtbot, tracking_service, library_service, monkeypatch
):
    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "History", setup_state=SetupState.READY)
    service.create_question(sheet.id, "1")
    second = service.create_question(sheet.id, "2")
    attempts = [service.add_attempt(second.id, status) for status in list(AttemptStatus) * 2]
    screen = tracker.TrackerScreen(service, library_service, QUndoStack(), initial_question_set_id=sheet.id)
    qtbot.addWidget(screen)
    screen.show()
    stack = screen.question_cells[second.id].attempt_stack
    opened = []
    monkeypatch.setattr(tracker.AttemptEditorDialog, "exec", lambda d: opened.append(d.attempt.id))
    monkeypatch.setattr(tracker.QuestionAttemptsDialog, "exec", lambda d: opened.append(d.attempts_table.rowCount()))
    square = stack.findChild(tracker.SquareButton)
    qtbot.mouseClick(square, Qt.MouseButton.LeftButton)
    assert screen.selected_question_id == second.id
    assert not opened
    buttons = sorted(stack.findChildren(QPushButton), key=lambda b: b.y())
    assert [button.property("attemptId") for button in buttons] == [a.id for a in attempts[:-5:-1]]
    for button, attempt in zip(buttons, reversed(attempts)):
        assert tracker.ATTEMPT_STYLES[attempt.status].colour in button.styleSheet()
    buttons[-1].click()
    screen.history_button.click()
    assert opened == [attempts[-4].id, len(attempts)]
    assert service.attempts_for_question(second.id) == tuple(attempts)


def test_module_sections_and_sheet_title_open_the_corresponding_pdf(
    qtbot, application_paths, tracking_service, library_service, pdf_factory, tmp_path
):
    from question_tracker.app import MainWindow
    from question_tracker.domain.library import DocumentType

    library_service.create_year("Year 1")
    library_service.create_module("Year 1", "Algebra")
    files = [library_service.import_pdf(pdf_factory(tmp_path / name), "Year 1", "Algebra", kind)
             for name, kind in (("Sheet.pdf", DocumentType.PROBLEM_SHEET), ("Exam.pdf", DocumentType.PAST_PAPER))]
    sheets = library_service.question_sets_for_module("Year 1", "Algebra")
    for sheet in sheets:
        tracking_service.create_question(sheet.id, "1")
        tracking_service.finish_question_set_setup(sheet.id)
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    window.show_tracker(sheets[0].id)
    screen = window.centralWidget()
    assert screen.navigation_tree is None
    assert window.sheet_action.isVisible()
    assert [h.text() for h in screen.findChildren(QLabel, "trackerCategory")] == ["Example sheets", "Assessed sheets", "Past papers"]
    screen.findChild(QPushButton, f"questionSetHeading-{sheets[1].id}").click()
    workspace = window.centralWidget()
    assert workspace.active_question_set_id == sheets[1].id
    assert workspace.left_pane.current_file_id == files[1].id
    assert not window.sheet_action.isVisible()
