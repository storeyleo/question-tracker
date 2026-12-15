from PySide6.QtCore import Qt
from PySide6.QtGui import QUndoStack
from PySide6.QtWidgets import QDialog, QPushButton

from question_tracker.domain.tracking import AttemptStatus
from question_tracker.ui.marking import CompactTrackerWidget
from question_tracker.ui.tracker import QuestionAttemptsDialog, SquareButton, TopicBandLabel


def test_compact_selection_and_bounded_history(qtbot, tracking_service, library_service, monkeypatch):
    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "Sheet 1")
    service.append_question_structure(sheet.id, ((0, 0),))
    service.finish_question_set_setup(sheet.id)
    first, second = service.leaf_questions(sheet.id)
    topic = service.create_topic(sheet.id, "Basis")
    for leaf in (first, second):
        service.assign_topic(leaf.id, topic.id)
    attempts = [service.add_attempt(second.id, status) for status in list(AttemptStatus) * 2]
    panel = CompactTrackerWidget(service, library_service, QUndoStack())
    qtbot.addWidget(panel)
    panel.set_active_question_set(sheet.id)
    panel.show()
    assert len(panel.strip.findChildren(TopicBandLabel)) == 1
    cell = panel.strip.question_cells[second.id]
    stack = cell.attempt_stack
    buttons = sorted(stack.findChildren(QPushButton), key=lambda button: button.y())
    assert [button.property("attemptId") for button in buttons] == [a.id for a in reversed(attempts[-4:])]
    assert isinstance(buttons[0], SquareButton)
    assert all(button.height() < buttons[0].height() for button in buttons[1:])
    qtbot.mouseClick(buttons[0], Qt.MouseButton.LeftButton)
    assert panel.selected_question_id == second.id and cell.is_selected
    opened = []

    def inspect(dialog):
        opened.append((dialog.question_id, dialog.attempts_table.rowCount()))
        return QDialog.DialogCode.Rejected

    monkeypatch.setattr(QuestionAttemptsDialog, "exec", inspect)
    panel.history_button.click()
    assert opened == [(second.id, 8)]


def test_compact_strip_follows_selection_on_marking_and_resize(qtbot, tracking_service, library_service, monkeypatch):
    from question_tracker.application.tracker_appearance import TrackerAppearance
    from question_tracker.ui import marking

    # Guarantee overflow at 720px regardless of the machine's saved preset.
    appearance = TrackerAppearance(question_box_size=52, question_box_height=38)
    monkeypatch.setattr(marking, "load_tracker_appearance", lambda: appearance)
    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "Long sheet")
    service.append_question_structure(sheet.id, ((),) * 26)
    service.finish_question_set_setup(sheet.id)
    leaves = service.leaf_questions(sheet.id)
    panel = CompactTrackerWidget(service, library_service, QUndoStack())
    qtbot.addWidget(panel)
    panel.resize(1200, 180)
    panel.set_active_question_set(sheet.id, leaves[-2].id)
    panel.show()
    panel.resize(720, 180)
    button = panel.strip.question_cells[leaves[0].id].findChild(SquareButton)
    assert button.width() == round(52 * marking.COMPACT_TRACKER_SCALE)
    assert button.height() == round(38 * marking.COMPACT_TRACKER_SCALE)
    scroll = panel.strip._scroll

    def assert_visible():
        selected = panel.strip.question_cells[panel.selected_question_id]
        assert scroll.viewport().rect().contains(selected.mapTo(scroll.viewport(), selected.rect().center()))
        assert scroll.verticalScrollBar().maximum() == 0
        assert panel.history_button.geometry().right() < panel.width()
        assert abs(panel.active_selector.geometry().center().y() - panel.history_button.geometry().center().y()) <= 1

    qtbot.waitUntil(assert_visible)
    assert scroll.horizontalScrollBar().value() > 0
    panel.status_buttons[AttemptStatus.CORRECT].click()
    assert panel.selected_question_id == leaves[-1].id
    qtbot.waitUntil(assert_visible)
    panel.select_question(leaves[0].id)
    qtbot.waitUntil(assert_visible)
    assert scroll.horizontalScrollBar().value() == 0
    panel.undo_stack.undo()
    assert service.attempts_for_question(leaves[-2].id) == ()
    panel.undo_stack.clear()
    panel.set_active_question_set(None)
    assert panel.strip.isHidden() and panel.history_button.isHidden()
