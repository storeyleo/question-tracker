import pytest
from PySide6.QtWidgets import QMessageBox

from question_tracker.application.tracker_view import build_tracker_snapshot
from question_tracker.application.tracking_service import TrackingService, ValidationError
from question_tracker.domain.questions import DEFAULT_COUNTERS, QuestionCounter, roman_label
from question_tracker.persistence.database import Database
from question_tracker.ui.counter_dialog import CounterDialog
from question_tracker.ui.question_editor import QuestionEditorDialog
from question_tracker.ui.quick_builder import QuickBuilderDialog


def labels(service, sheet):
    return [c.visible_label for c in build_tracker_snapshot(service, sheet.id).columns]


def test_sequence_boundaries():
    assert QuestionCounter("letters").available(28)[-3:] == ("z", "aa", "ab")
    assert QuestionCounter("LETTERS").available(2, {"A", "C"}) == ("B", "D")
    assert QuestionCounter("ROMAN").available(4) == ("I", "II", "III", "IV")
    assert [roman_label(i) for i in (40, 49, 90, 100)] == ["xl", "xlix", "xc", "c"]
    for invalid in ((), ("x", "x"), ("", "x"), ("x,y",)):
        with pytest.raises(ValueError):
            QuestionCounter("custom", invalid)


def test_counters_match_grid_builder_and_manual_suggestions(qtbot, tracking_service, database):
    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "Forces")
    other = service.create_question_set("problem_sheet", "Motion")
    editor = QuestionEditorDialog(service, sheet.id)
    qtbot.addWidget(editor)
    dialog = CounterDialog(service, sheet.id, editor)
    qtbot.addWidget(dialog)
    for combo, kind in zip(dialog.kinds, ("letters", "roman", "numbers")):
        combo.setCurrentIndex(combo.findData(kind))
    dialog.save_button.click()
    editor._refresh_questions()
    grid = editor.question_grid
    grid.draft.point(0, 2)
    grid.draft.point(1, 2)
    assert [grid.draft.index(0, col).data() for col in range(3)] == ["a", "i", "1"]
    assert grid.draft.index(1, 2).data() == "2"
    grid.commit()
    assert labels(service, sheet) == ["a.i)1", "a.i)2"]
    root = next(q for q in editor._questions if q.parent_id is None)
    assert editor._suggest_label(None) == "b"
    assert editor._suggest_label(root.id) == "ii"
    reopened = TrackingService(Database(database.path))
    assert reopened.question_counters(other.id) == DEFAULT_COUNTERS
    builder = QuickBuilderDialog(reopened, sheet.id)
    qtbot.addWidget(builder)
    builder.main_count.setValue(1)
    builder.child_counts[0].setValue(2)
    builder.grandchild_counts[0][1].setValue(2)
    assert builder.tree.topLevelItem(0).text(0) == "Question b"
    assert builder.tree.topLevelItem(0).child(1).text(0) == "Part ii   1, 2"
    builder.build_button.click()
    assert labels(reopened, sheet) == ["a.i)1", "a.i)2", "b.i", "b.ii)1", "b.ii)2"]


def test_custom_limits_and_exhaustion(qtbot, tracking_service):
    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "Custom")
    dialog = CounterDialog(service, sheet.id)
    qtbot.addWidget(dialog)
    for combo, field, values in zip(dialog.kinds, dialog.inputs, ("Intro", "A, B", "Proof, Result")):
        combo.setCurrentIndex(combo.findData("custom"))
        field.setText("A, A")
        assert not dialog.save_button.isEnabled()
        field.setText(values)
    dialog.save_button.click()
    for invalid in (((), ()), ((0, 0, 0),), ((3,),)):
        with pytest.raises(ValidationError):
            service.append_question_structure(sheet.id, invalid)
        assert not service.list_questions(sheet.id)
    editor = QuestionEditorDialog(service, sheet.id)
    qtbot.addWidget(editor)
    grid = editor.question_grid
    grid.draft.point(0, 2)
    grid.draft.point(1, 2)
    grid.draft.point(2, 2)
    assert grid.draft.limit
    grid.commit()
    assert not service.list_questions(sheet.id)
    grid.draft.point(1, 2)
    grid.commit()
    assert labels(service, sheet) == ["Intro.A)Proof", "Intro.A)Result"]
    assert not grid.draft.labels
    grid.preview(grid.draft.index(0, 0))
    grid.commit()
    assert len(service.leaf_questions(sheet.id)) == 2
    builder = QuickBuilderDialog(service, sheet.id)
    qtbot.addWidget(builder)
    assert not builder.build_button.isEnabled()


def test_renumber_confirmation_and_preservation(qtbot, monkeypatch, tracking_service):
    service = tracking_service
    sheet = service.create_question_set("problem_sheet", "History")
    service.append_question_structure(sheet.id, ((2, 1), (1,)))
    leaf = service.leaf_questions(sheet.id)[0]
    service.rename_question(leaf.id, "manual")
    service.set_question_note(leaf.id, "Keep")
    service.set_question_bookmark(leaf.id, True)
    topic = service.create_topic(sheet.id, "Energy")
    service.assign_topic(leaf.id, topic.id)
    attempt = service.add_attempt(leaf.id, "correct")
    old = service.list_questions(sheet.id)
    counters = (QuestionCounter("LETTERS"), QuestionCounter("ROMAN"), QuestionCounter("numbers"))
    service.set_question_counters(sheet.id, counters)
    assert service.list_questions(sheet.id) == old
    short = (counters[0], QuestionCounter("custom", ("only",)), counters[2])
    with pytest.raises(ValidationError):
        service.set_question_counters(sheet.id, short, renumber_levels=(0, 1))
    assert service.question_counters(sheet.id) == counters
    assert service.list_questions(sheet.id) == old
    dialog = CounterDialog(service, sheet.id)
    qtbot.addWidget(dialog)
    for box in dialog.renumber[:2]:
        box.setChecked(True)
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Cancel)
    dialog.save_button.click()
    assert service.list_questions(sheet.id) == old
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Yes)
    dialog.save_button.click()
    assert labels(service, sheet) == ["A.I)manual", "A.I)ii", "A.II)i", "B.I)i"]
    assert service.get_attempt(attempt.id) == attempt
    assert service.get_question(leaf.id).note == "Keep"
    assert service.get_question(leaf.id).bookmarked
    assert service.topic_ids_for_question(leaf.id) == (topic.id,)
