"""Local note editing and offline math previews. Source text stays plain."""
from functools import lru_cache
from html import escape
from io import BytesIO
import re

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, QUrl
from PySide6.QtGui import QImage, QPainter, QTextCursor, QTextDocument, QTextImageFormat
from PySide6.QtWidgets import (
    QLineEdit, QPlainTextEdit, QSizePolicy, QStackedWidget, QTextEdit, QWidget,
)

from question_tracker.ui.tracker_commands import EditQuestionNoteCommand, EditSelectionNotesCommand, EditSheetNoteCommand


MATH = re.compile(r"(?<!\\)(\$\$|\$)((?:\\\$|[^$])+?)\1")


@lru_cache(maxsize=128)
def _formula(expression, pixels, colour):
    from matplotlib import rc_context
    from matplotlib.mathtext import math_to_image
    from matplotlib.font_manager import FontProperties

    stream = BytesIO()
    with rc_context({"savefig.transparent": True}):
        math_to_image(f"$ {expression} $", stream, prop=FontProperties(size=pixels),
                      dpi=144, format="png", color=colour)
    return QImage.fromData(stream.getvalue())


def render_note(document, source, colour, *, single_line=False):
    document.clear()
    cursor = QTextCursor(document)
    pixels = document.defaultFont().pixelSize()
    if pixels < 1:
        pixels = round(document.defaultFont().pointSizeF() * 96 / 72)
    start = 0
    for match in MATH.finditer(source):
        display = match[1] == "$$" and not single_line
        expression = " ".join(match[2].splitlines()).strip()
        if not expression or len(expression) > 1000:
            continue
        try:
            image = _formula(expression, pixels + (2 if display else 0), colour.name())
        except (ImportError, ValueError, RuntimeError, OverflowError, OSError):
            # Incomplete or unsupported TeX remains readable and editable.
            continue
        if image.isNull():
            continue
        cursor.insertText(source[start:match.start()])
        if display and cursor.positionInBlock():
            cursor.insertBlock()
        fmt = QTextImageFormat()
        fmt.setName(f"math-{match.start()}")
        scale = min(0.5, pixels * 1.25 / image.height()) if single_line else 0.5
        fmt.setWidth(image.width() * scale)
        fmt.setHeight(image.height() * scale)
        fmt.setVerticalAlignment(QTextImageFormat.VerticalAlignment.AlignMiddle)
        document.addResource(QTextDocument.ResourceType.ImageResource, QUrl(fmt.name()), image)
        cursor.insertImage(fmt)
        start = match.end()
        if display and start < len(source) and source[start] != "\n":
            cursor.insertBlock()
    cursor.insertText(source[start:])


class NotePreview(QTextEdit):
    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def changeEvent(self, event):
        super().changeEvent(event)
        if (event.type() == QEvent.Type.PaletteChange and getattr(self, "_math_source", "")
                and not self.document().isEmpty() and self.palette().text().color() != self._ink):
            self.display(self._math_source)

    def display(self, source):
        self._ink = self.palette().text().color()
        self._math_source = source if MATH.search(source) else ""
        render_note(self.document(), source, self._ink)
        self.moveCursor(QTextCursor.MoveOperation.Start)


class SheetNote(QWidget):
    def __init__(self, sheet, tracker):
        super().__init__()
        self.tracker = tracker
        self.sheet = sheet
        self.setObjectName(f"sheetNote-{sheet.id}")
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        font = self.font()
        font.setPixelSize(tracker.appearance.sheet_note_size)
        self.setFont(font)
        self.setFixedHeight(self.fontMetrics().height() + 10)
        self.setToolTip(escape(sheet.general_note))
        self.document = QTextDocument(self)
        self.document.setDefaultFont(font)
        self.document.setDocumentMargin(0)
        self.colour = self.palette().placeholderText().color()
        render_note(self.document, " ".join(sheet.general_note.splitlines()), self.colour,
                    single_line=True)
        self.editor = QLineEdit(self)
        self.editor.setAccessibleName("Sheet note")
        self.editor.hide()
        self.editor.installEventFilter(self)
        self.editor.editingFinished.connect(self.finish)

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def resizeEvent(self, event):
        self.editor.setGeometry(self.rect())

    def paintEvent(self, event):
        if self.editor.isVisible():
            return
        painter = QPainter(self)
        painter.setPen(self.colour)
        if not self.sheet.general_note:
            if self.underMouse():
                painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, "Add note\u2026")
            return
        if self.document.idealWidth() > self.width():
            width = self.width() - self.fontMetrics().horizontalAdvance("\u2026")
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "\u2026")
            painter.setClipRect(0, 0, max(0, width), self.height())
        painter.translate(0, (self.height() - self.document.size().height()) / 2)
        self.document.documentLayout().draw(painter, self._context())

    def _context(self):
        from PySide6.QtGui import QAbstractTextDocumentLayout, QPalette
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.ColorRole.Text, self.colour)
        return context

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.editor.setText(self.sheet.general_note)
            self.editor.show()
            self.editor.setFocus()
            self.editor.end(False)

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
            self.editor.hide()
            return True
        return False

    def finish(self):
        if self.editor.isHidden():
            return
        self.editor.hide()
        value = self.editor.text()
        if value != self.sheet.general_note:
            self.tracker.undo_stack.push(EditSheetNoteCommand(
                self.tracker.service, self.sheet.id, self.sheet.general_note, value
            ))


class QuestionNote(QStackedWidget):
    """Stay attached to the selection even when undo rebuilds its cell."""

    def __init__(self, tracker, cells, reveal):
        super().__init__(tracker)
        self.tracker = tracker
        self.cells = cells
        self.reveal = reveal
        self.question_id = None
        self.session = None
        self.source = ""
        self.setObjectName("questionNote")
        self.setStyleSheet("#questionNote { background: palette(base); border: 1px solid palette(mid); border-radius: 5px; padding: 3px; }")
        self.preview = NotePreview()
        self.preview.viewport().setCursor(Qt.CursorShape.IBeamCursor)
        self.editor = QPlainTextEdit()
        self.editor.setObjectName("questionNoteEditor")
        self.editor.setAccessibleName("Question note")
        self.editor.setPlaceholderText("Add a note\u2026")
        self.editor.setTabChangesFocus(True)
        self.editor.installEventFilter(self)
        self.preview.viewport().installEventFilter(self)
        self.addWidget(self.preview)
        self.addWidget(self.editor)
        self.save_timer = QTimer(self, singleShot=True, interval=400)
        self.save_timer.timeout.connect(self.save)
        self.editor.textChanged.connect(self.changed)
        self.follow = QTimer(self, interval=60)
        self.follow.timeout.connect(self.place)
        self.hide()

    def select(self, question):
        if question.id == self.question_id and self.session is not None:
            return
        self.question_id = question.id
        values = {self.cells()[q].column.question.note for q in self.tracker.selection.ids}
        self.source = question.note if len(values) == 1 else ""
        self.tracker.note_button.setToolTip(self.source or "Edit selected question note")
        if len(values) > 1:
            self.tracker.note_button.setToolTip("Append a shared note without replacing existing notes")
        self.show_preview()

    def show_preview(self):
        self.session = None
        self.setCurrentWidget(self.preview)
        if self.source:
            self.preview.display(self.source)
            self.follow.start()
            self.place()
        else:
            self.follow.stop()
            self.hide()

    def start_typing(self, event):
        if (self.session is not None or not self.tracker.isVisible()
                or not self.tracker.selected_question_id or not event.text()
                or not event.text().isprintable() or event.text() in "1234"
                or event.modifiers() & (Qt.KeyboardModifier.ControlModifier |
                                        Qt.KeyboardModifier.AltModifier |
                                        Qt.KeyboardModifier.MetaModifier)):
            return False
        self.edit()
        self.editor.insertPlainText(event.text())
        event.accept()
        return True

    def edit(self):
        key = self.tracker.selected_question_id
        if key is None:
            return
        if self.session is None:
            self.question_id = key
            self.originals = {q: self.cells()[q].column.question.note for q in self.tracker.selection.ids}
            self.mixed = len(set(self.originals.values())) > 1
            self.source = "" if self.mixed else self.originals[key]
            self.editor.setPlaceholderText(
                f"Append to {len(self.originals)} notes (existing text kept)" if self.mixed
                else "Add a note\u2026"
            )
            self.editor.setPlainText(self.source)
            self.editor.moveCursor(QTextCursor.MoveOperation.End)
            self.session = object()
        self.reveal()
        self.setCurrentWidget(self.editor)
        self.follow.start()
        self.place()
        self.editor.setFocus()

    def changed(self):
        if self.session is not None:
            self.save_timer.start()

    def save(self):
        self.save_timer.stop()
        value = self.editor.toPlainText()
        if self.session is not None and self.source != value:
            before, self.source = self.source, value
            if len(self.originals) > 1:
                after = {key: ("\n".join(filter(None, (old, value))) if self.mixed else value)
                         for key, old in self.originals.items()}
                self.tracker.undo_stack.push(EditSelectionNotesCommand(
                    self.tracker.service, self.originals, after, self.session
                ))
                return
            self.tracker.undo_stack.push(EditQuestionNoteCommand(
                self.tracker.service, self.question_id, before, value, self.session
            ))

    def finish(self):
        if self.session is not None:
            self.save()
            self.show_preview()

    def eventFilter(self, watched, event):
        if watched is self.editor:
            if event.type() == QEvent.Type.FocusOut:
                self.finish()
            elif event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.tracker.setFocus()
                return True
        elif event.type() == QEvent.Type.MouseButtonPress and event.button() == Qt.MouseButton.LeftButton:
            self.edit()
            return True
        return False

    def place(self):
        cell = self.cells().get(self.question_id)
        if (not cell or self.question_id != self.tracker.selected_question_id
                or not cell.isVisible() or cell.visibleRegion().isEmpty()):
            self.hide()
            return
        host = self.parentWidget()
        point = cell.mapTo(host, QPoint(0, 0))
        width = min(290, max(1, host.width() - 12))
        height = 94 if self.session else min(132, max(44, int(self.preview.document().size().height()) + 16))
        limit = getattr(self.tracker, "toolbar", host)
        bottom = limit.y() if limit is not host else host.height()
        y = point.y() + cell.height() + 3
        if y + height > bottom:
            y = point.y() - height - 4
        x = min(max(6, point.x()), host.width() - width - 6)
        self.setGeometry(x, max(3, y), width, height)
        if self.isHidden():
            self.show()
            self.raise_()
