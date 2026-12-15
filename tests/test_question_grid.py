import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication

from question_tracker.domain.questions import visible_question_label
from question_tracker.ui.question_editor import QuestionEditorDialog


@pytest.fixture
def editor(qtbot, tracking_service):
    sheet = tracking_service.create_question_set("problem_sheet", "Grid")
    dialog = QuestionEditorDialog(tracking_service, sheet.id)
    qtbot.addWidget(dialog)
    dialog.show()
    qtbot.waitExposed(dialog)
    return dialog


def point(grid, row, column):
    return grid.visualRect(grid.draft.index(row, column)).center()


def leaves(editor):
    questions = editor.service.list_questions(editor.question_set_id)
    return [visible_question_label(q.id, questions)
            for q in editor.service.leaf_questions(editor.question_set_id)]


def test_hover_drag_and_release_append_mixed_hierarchy(qtbot, editor):
    grid = editor.question_grid
    target = grid.viewport()
    qtbot.mousePress(target, Qt.MouseButton.LeftButton, pos=point(grid, 0, 0))
    for row, col in ((0, 1), (0, 2), (1, 2), (1, 1), (2, 1), (2, 0), (3, 0)):
        qtbot.mouseMove(target, point(grid, row, col))
    assert grid.draft.counts() == ((2, 0), ())
    assert editor.grid_hint.text().startswith("4 markable")
    assert leaves(editor) == []
    qtbot.mouseRelease(target, Qt.MouseButton.LeftButton, pos=point(grid, 3, 0))
    assert leaves(editor) == ["1.a)i", "1.a)ii", "1.b", "2"]
    assert editor.question_tree.topLevelItemCount() == 2
    assert grid.draft.labels[0] == "3"
    editor.grid_button.click()
    assert not grid.isVisible()
    assert editor.question_tree.isVisible()


def test_click_uses_next_unused_numbers_and_keeps_history(qtbot, editor):
    service = editor.service
    q = service.create_question(editor.question_set_id, "2")
    attempt = service.add_attempt(q.id, "correct")
    editor._refresh_questions()
    grid = editor.question_grid
    qtbot.mouseMove(grid.viewport(), point(grid, 1, 0))
    assert grid.draft.index(0, 0).data() == "1"
    assert grid.draft.index(1, 0).data() == "3"
    qtbot.mouseClick(grid.viewport(), Qt.MouseButton.LeftButton, pos=point(grid, 1, 0))
    assert leaves(editor) == ["2", "1", "3"]
    assert service.get_attempt(attempt.id) == attempt


def test_cancel_and_keyboard_build(qtbot, editor):
    grid = editor.question_grid
    qtbot.mouseMove(grid.viewport(), point(grid, 3, 0))
    assert len(grid.draft.rows) == 4
    qtbot.mouseMove(editor.general_note_edit.viewport(), QPoint(5, 5))
    assert not grid.draft.rows
    qtbot.mouseMove(grid.viewport(), point(grid, 1, 0))
    qtbot.keyClick(editor.display_name_edit, Qt.Key.Key_Escape)
    assert editor.isVisible() and not grid.draft.rows
    grid.setFocus()
    qtbot.keyClick(grid, Qt.Key.Key_Down)
    qtbot.keyClick(grid, Qt.Key.Key_Escape)
    assert editor.isVisible() and not grid.draft.rows and not leaves(editor)
    for key in ("Down", "Right", "Down", "Right", "Down", "Return"):
        qtbot.keyClick(grid, getattr(Qt.Key, "Key_" + key))
    assert leaves(editor) == ["1.a", "1.b)i", "1.b)ii"]


def test_wheel_extends_preview_and_backtracking_shrinks_it(qtbot, editor):
    grid = editor.question_grid
    pos = point(grid, 2, 0)
    qtbot.mouseMove(grid.viewport(), pos)
    event = QWheelEvent(pos, grid.viewport().mapToGlobal(pos), QPoint(), QPoint(0, -120),
                        Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                        Qt.ScrollPhase.ScrollUpdate, False)
    QApplication.sendEvent(grid.viewport(), event)
    assert len(grid.draft.rows) > 3
    assert not leaves(editor)
    grid.verticalScrollBar().setValue(0)
    qtbot.mouseMove(grid.viewport(), point(grid, 1, 0))
    assert grid.draft.counts() == ((), ())


def test_limits_prevent_partial_commit_and_allow_last_root_parts(editor):
    grid = editor.question_grid
    draft = grid.draft
    draft.point(99, 0)
    draft.point(99, 1)
    draft.point(100, 1)
    assert len(draft.counts()) == 100 and draft.counts()[-1] == (0, 0)
    draft.clear()
    draft.point(0, 1)
    draft.point(26, 1)
    assert draft.limit
    grid.commit()
    assert not leaves(editor)
    draft.point(25, 1)
    draft.point(25, 2)
    draft.point(45, 2)
    assert draft.limit
    draft.point(44, 2)
    assert not draft.limit
    assert draft.counts()[0][-1] == 20
    assert draft.index(44, 2).data() == "xx"
