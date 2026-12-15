from __future__ import annotations

from PySide6.QtGui import QUndoCommand

from question_tracker.application.tracking_service import TrackingService
from question_tracker.domain.tracking import Attempt, AttemptStatus


class AddAttemptCommand(QUndoCommand):
    def __init__(
        self,
        service: TrackingService,
        question_id: str,
        status: AttemptStatus,
    ) -> None:
        super().__init__(f"Mark question {status.value.replace('_', ' ')}")
        self.service = service
        self.question_id = question_id
        self.status = status
        self.attempt: Attempt | None = None

    def redo(self) -> None:
        if self.attempt is None:
            self.attempt = self.service.add_attempt(self.question_id, self.status)
        else:
            self.service.restore_attempt(self.attempt)

    def undo(self) -> None:
        assert self.attempt is not None
        self.service.delete_attempt(self.attempt.id)


class EditAttemptCommand(QUndoCommand):
    def __init__(
        self,
        service: TrackingService,
        before: Attempt,
        status: AttemptStatus,
        note: str,
    ) -> None:
        super().__init__("Edit attempt")
        self.service = service
        self.before = before
        self.status = status
        self.note = note

    def redo(self) -> None:
        self.service.edit_attempt(
            self.before.id,
            status=self.status,
            timestamp=self.before.timestamp,
            note=self.note,
        )

    def undo(self) -> None:
        self.service.edit_attempt(
            self.before.id,
            status=self.before.status,
            timestamp=self.before.timestamp,
            note=self.before.note,
        )


class DeleteAttemptCommand(QUndoCommand):
    def __init__(self, service: TrackingService, attempt: Attempt) -> None:
        super().__init__("Delete attempt")
        self.service = service
        self.attempt = attempt

    def redo(self) -> None:
        self.service.delete_attempt(self.attempt.id)

    def undo(self) -> None:
        self.service.restore_attempt(self.attempt)


class DeleteAttemptsCommand(QUndoCommand):
    def __init__(
        self, service: TrackingService, attempts: tuple[Attempt, ...]
    ) -> None:
        super().__init__(f"Delete {len(attempts)} attempts")
        self.service = service
        self.attempts = attempts

    def redo(self) -> None:
        for attempt in self.attempts:
            self.service.delete_attempt(attempt.id)

    def undo(self) -> None:
        for attempt in self.attempts:
            self.service.restore_attempt(attempt)


class SetBookmarkCommand(QUndoCommand):
    def __init__(
        self,
        service: TrackingService,
        question_id: str,
        before: bool,
        after: bool,
        *, bookmark_type_id: str | None = None,
    ) -> None:
        super().__init__("Toggle question bookmark")
        self.service = service
        self.question_id = question_id
        self.before = before
        self.after = after
        self.bookmark_type_id = bookmark_type_id or service.list_bookmark_types()[0].id

    def redo(self) -> None:
        self.service.set_question_bookmark(self.question_id, self.after, bookmark_type_id=self.bookmark_type_id)

    def undo(self) -> None:
        self.service.set_question_bookmark(self.question_id, self.before, bookmark_type_id=self.bookmark_type_id)


class EditQuestionNoteCommand(QUndoCommand):
    def __init__(
        self,
        service: TrackingService,
        question_id: str,
        before: str,
        after: str,
        session=None,
    ) -> None:
        super().__init__("Edit question note")
        self.service = service
        self.question_id = question_id
        self.before = before
        self.after = after
        self.session = session

    def id(self):
        return 101 if self.session is not None else -1

    def mergeWith(self, other):
        if not isinstance(other, EditQuestionNoteCommand) or self.session is not other.session:
            return False
        self.after = other.after
        self.setObsolete(self.before == self.after)
        return True

    def redo(self) -> None:
        self.service.set_question_note(self.question_id, self.after)

    def undo(self) -> None:
        self.service.set_question_note(self.question_id, self.before)


class EditSheetNoteCommand(QUndoCommand):
    def __init__(self, service, sheet_id, before, after):
        super().__init__("Edit sheet note")
        self.service = service
        self.sheet_id = sheet_id
        self.before = before
        self.after = after

    def redo(self):
        self.service.set_question_set_note(self.sheet_id, self.after)

    def undo(self):
        self.service.set_question_set_note(self.sheet_id, self.before)


def push_group(stack, title, commands):
    """Refresh the views once and keep the whole action undoable in one step."""
    if len(commands) == 1:
        stack.push(commands[0])
    elif commands:
        stack.beginMacro(title)
        try:
            for command in commands:
                stack.push(command)
        finally:
            stack.endMacro()


class SetLabelCommand(QUndoCommand):
    def __init__(self, service, before, after):
        super().__init__("Change question labels")
        self.service = service
        self.before = before
        self.after = after

    def redo(self):
        self.service.replace_question_labels(self.after)

    def undo(self):
        self.service.replace_question_labels(self.before)


class EditSelectionNotesCommand(QUndoCommand):
    def __init__(self, service, before, after, session):
        super().__init__(f"Edit {len(before)} question notes")
        self.service = service
        self.before = before
        self.after = after
        self.session = session

    def id(self):
        return 102

    def mergeWith(self, other):
        if not isinstance(other, EditSelectionNotesCommand) or self.session is not other.session:
            return False
        self.after = other.after
        self.setObsolete(self.before == self.after)
        return True

    def redo(self):
        for key, value in self.after.items():
            self.service.set_question_note(key, value)

    def undo(self):
        for key, value in self.before.items():
            self.service.set_question_note(key, value)


class SetBookmarkColourCommand(QUndoCommand):
    def __init__(self, service, item, colour):
        super().__init__(f"Change {item.name} bookmark colour")
        self.service = service
        self.item = item
        self.colour = colour

    def redo(self):
        self.service.set_bookmark_colour(self.item.id, self.colour)

    def undo(self):
        self.service.set_bookmark_colour(self.item.id, self.item.colour)
