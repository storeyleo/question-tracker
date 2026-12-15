"""Shared selection behaviour for the tracker grid and compact marking strip."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QMenu, QToolButton

from question_tracker.ui.shell import _icon

from question_tracker.ui.tracker_commands import SetLabelCommand
from question_tracker.ui.dialogs import swatch


class QuestionSelection:
    def __init__(self):
        self.ids = ()
        self.anchor = None

    def clear(self):
        self.ids = ()
        self.anchor = None

    def choose(self, key, sheet, cells, modifiers=Qt.KeyboardModifier.NoModifier, *, restore=False):
        """Range order follows visible leaves, independent of visual wrapping."""
        order = [column.question.id for column in sheet.columns]
        previous = set(self.ids)
        chosen = {key}
        if restore and key in previous:
            chosen = previous.intersection(order)
        elif self.anchor in order and modifiers & Qt.KeyboardModifier.ShiftModifier:
            first, last = sorted((order.index(self.anchor), order.index(key)))
            chosen = set(order[first:last + 1])
            if modifiers & Qt.KeyboardModifier.ControlModifier:
                chosen.update(previous.intersection(order))
        elif self.anchor in order and modifiers & Qt.KeyboardModifier.ControlModifier:
            chosen = previous.intersection(order) ^ {key}
            if not chosen:
                chosen = {key}
            if key not in chosen:
                key = next(q for q in reversed(order) if q in chosen)
            self.anchor = key
        else:
            self.anchor = key
        if self.anchor not in chosen:
            self.anchor = key
        self.ids = tuple(q for q in order if q in chosen)
        for q in previous | chosen:
            if q in cells:
                cells[q].set_selected(q in chosen)
        return key

    def caption(self, label):
        return f"{len(self.ids)} selected" if len(self.ids) > 1 else label


def label_button(tracker):
    button = QToolButton()
    button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    button.setAccessibleName("Label")
    button.setIcon(_icon("Label", tracker.palette().text().color().name()))
    button.setObjectName("selectionLabelButton")
    button.setToolTip("Apply or clear a sheet label for the selection")
    menu = QMenu(button)
    button.setMenu(menu)

    def populate():
        menu.clear()
        ids = tracker.selection.ids
        if not ids:
            return
        service = tracker.service
        labels = service.list_topics(tracker.snapshot.question_set.id)
        before = {q: service.topic_ids_for_question(q) for q in ids}

        def apply(label_id, checked=False):
            after = {}
            for key, old in before.items():
                if label_id is None:
                    after[key] = ()
                elif checked:
                    after[key] = old if label_id in old else (*old, label_id)
                else:
                    after[key] = tuple(item for item in old if item != label_id)
            if after != before:
                tracker.undo_stack.push(SetLabelCommand(service, before, after))

        if not labels:
            menu.addAction("Create labels in Question Setup").setEnabled(False)
        for label in labels:
            action = menu.addAction(swatch(label.colour), label.title)
            action.setCheckable(True)
            action.setChecked(all(label.id in old for old in before.values()))
            action.triggered.connect(lambda checked=False, key=label.id: apply(key, checked))
        menu.addSeparator()
        clear = menu.addAction("Clear labels")
        clear.setEnabled(any(before.values()))
        clear.triggered.connect(lambda: apply(None))

    menu.aboutToShow.connect(populate)
    return button
