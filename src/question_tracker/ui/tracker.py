from __future__ import annotations

from collections import defaultdict
from itertools import groupby
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QEvent, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QAction, QColor, QDrag, QKeySequence, QPainter, QPalette, QPen, QPixmap, QPolygon, QShortcut, QUndoStack
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QGraphicsDropShadowEffect,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from question_tracker.application.tracker_tabs import TrackerTabs
from question_tracker.ui.notes import MATH, QuestionNote, SheetNote, NotePreview
from question_tracker.ui.tracker_columns import TrackerColumns
from question_tracker.ui.shell import NameButton, NameLabel, _icon
from question_tracker.ui.reference_dialog import ReferenceDialog
from question_tracker.ui.dialogs import dialog_layout, divider, heading, hint, primary, swatch
from question_tracker.application.library_service import LibraryService
from question_tracker.application.tracker_appearance import (
    DEFAULT_APPEARANCE,
    TrackerAppearance,
    load_tracker_appearance,
)
from question_tracker.application.tracker_view import (
    ModuleTrackerSnapshot,
    QuestionColumn,
    TrackerSnapshot,
    adjacent_leaf_id,
    build_module_tracker_snapshot,
    wrapped_question_rows,
)
from question_tracker.application.tracking_service import TrackingService
from question_tracker.domain.library import (
    DocumentType,
    FileAvailability,
    FileRole,
    ManagedFile,
)
from question_tracker.domain.tracking import (
    Attempt,
    AttemptStatus,
    QuestionSet,
    QuestionSetKind,
    SetupState,
    latest_attempt,
)
from question_tracker.ui.colours import contrasting_text_colour
from question_tracker.ui.tracker_appearance_dialog import TrackerAppearanceDialog
from question_tracker.ui.question_editor import QuestionEditorDialog
from question_tracker.ui.bookmark_controls import (
    BookmarkButton, bookmark_icon, install_bookmark_menu, ribbon_pixmap, toggle_default_bookmark,
)
from question_tracker.ui.preferences import (
    UiPreferences, MIN_ZOOM_PERCENT, MAX_ZOOM_PERCENT, DEFAULT_ZOOM_PERCENT,
)
from question_tracker.ui.selection import QuestionSelection, label_button
from question_tracker.ui.tracker_commands import (
    push_group,
    AddAttemptCommand,
    DeleteAttemptCommand,
    DeleteAttemptsCommand,
    EditAttemptCommand,
)


@dataclass(frozen=True, slots=True)
class AttemptStyle:
    label: str
    colour: str
    text_colour: str = "white"


ATTEMPT_STYLES = {
    AttemptStatus.CORRECT: AttemptStyle("Correct", "#2e8b57"),
    AttemptStatus.PARTIAL: AttemptStyle("Partial", "#e69500", "black"),
    AttemptStatus.INCORRECT: AttemptStyle("Incorrect", "#c62828"),
    AttemptStatus.NO_START: AttemptStyle("No Start", "#741414"),
}

STATUS_SHORTCUTS = {
    "1": AttemptStatus.CORRECT,
    "2": AttemptStatus.PARTIAL,
    "3": AttemptStatus.INCORRECT,
    "4": AttemptStatus.NO_START,
}

ZOOM_STEP = 10


@dataclass(frozen=True, slots=True)
class TrackerMetrics:
    appearance: TrackerAppearance = DEFAULT_APPEARANCE
    cell_margin: int = 3
    stack_margin: int = 4
    selection_outline_thickness: int = 2
    heading_row_height: int = 20
    topic_row_height: int = 20
    topic_text_size: int = 10
    topic_line_thickness: int = 1
    vertical_spacing: int = 2

    @property
    def stack_width(self) -> int:
        return self.appearance.question_box_size + self.stack_margin * 2

    @property
    def cell_width(self) -> int:
        # Preserve the baseline's eight pixels around the stack.
        return self.stack_width + 8

    @property
    def horizontal_spacing(self) -> int:
        return self.appearance.horizontal_question_spacing


TRACKER_METRICS = TrackerMetrics()


def _scaled(value: float, scale: float) -> int:
    return max(1, round(value * scale))


def _text_pixels(size: int, scale: float) -> int:
    """Use the configured pixel size at the default tracker zoom."""
    return max(1, round(size * scale * 100 / DEFAULT_ZOOM_PERCENT))


class HierarchyHeadingLabel(QLabel):
    """Main-tracker heading; its grid span, never its text, determines width."""

    def __init__(self, text: str, appearance: TrackerAppearance, scale: float, *, level: int | None = None) -> None:
        super().__init__(text)
        self._leaf_span: tuple[QWidget, QWidget] | None = None
        metrics = TrackerMetrics(appearance)
        self.line_thickness = _scaled(appearance.hierarchy_line_thickness, scale)
        self._label_gap = _scaled(metrics.cell_margin, scale)
        font = self.font()
        # Marking keeps its centred headings. Tracker supplies the hierarchy level.
        self.level = level
        size = appearance.letter_text_size if level == 1 else appearance.hierarchy_heading_text_size
        font.setPixelSize(_text_pixels(size, scale))
        font.setBold(False)
        self.setFont(font)
        self.setFixedHeight(max(self.fontMetrics().height(), _scaled(metrics.heading_row_height, scale)))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def set_leaf_span(self, first: QWidget, last: QWidget) -> None:
        self._leaf_span = (first, last)
        self.update()

    def visible_span_rect(self) -> QRect:
        """Paint bounds in heading coordinates, excluding allocated grid slack."""
        if self._leaf_span is None:
            return QRect()
        first, last = self._leaf_span
        # Headings and question cells are siblings in the same grid container.
        left = first.geometry().left() - self.geometry().left()
        right = last.geometry().right() - self.geometry().left()
        return QRect(left, 0, right - left + 1, self.height()).intersected(self.contentsRect())

    def paintEvent(self, event) -> None:
        rect = self.visible_span_rect()
        if rect.isEmpty():
            return
        painter = QPainter(self)
        # Clip pen caps/thickness as well as text to the descendant edges.
        painter.setClipRect(rect)
        painter.setFont(self.font())
        colour = self.palette().color(self.foregroundRole())
        painter.setPen(colour)
        text = self.fontMetrics().elidedText(
            self.text(), Qt.TextElideMode.ElideRight, rect.width()
        )
        if self.level is not None:
            first, last = self._leaf_span
            # Centre the identifier on the first square and draw only to its right.
            x = rect.left() + first.width() // 2
            width = self.fontMetrics().horizontalAdvance(text)
            start = max(rect.left(), x - width // 2)
            painter.drawText(rect.adjusted(start - rect.left(), 0, 0, 0),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
            line_start = start + width + self._label_gap
            line_end = rect.right() - self._label_gap
            if first is not last and line_start < line_end:
                painter.setPen(QPen(self.palette().mid().color(), self.line_thickness))
                painter.drawLine(line_start, rect.center().y(), line_end, rect.center().y())
            return
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
        if self._leaf_span[0] is not self._leaf_span[1]:
            gap = self.fontMetrics().horizontalAdvance(text) // 2 + self._label_gap + 1
            centre = rect.center()
            painter.setPen(QPen(self.palette().mid().color(), self.line_thickness))
            if centre.x() - gap > rect.left():
                painter.drawLine(rect.left(), centre.y(), centre.x() - gap, centre.y())
                painter.drawLine(centre.x() + gap, centre.y(), rect.right(), centre.y())


class TopicBandLabel(QLabel):
    """Main-tracker annotation sized by its grid span, not its title."""

    def __init__(self, text: str, colour: str, scale: float,
                 appearance: TrackerAppearance = DEFAULT_APPEARANCE, *, font_size=None, band_height=None) -> None:
        super().__init__(text)
        self.continuation = False
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.topic_colour = QColor(colour)
        self.contrast_colour = QColor(contrasting_text_colour(colour))
        self.line_thickness = _scaled(TRACKER_METRICS.topic_line_thickness, scale)
        self._label_gap = _scaled(TRACKER_METRICS.cell_margin, scale)
        font = self.font()
        font.setPixelSize(_text_pixels(font_size or appearance.label_text_size, scale))
        font.setBold(False)
        self.setFont(font)
        self.setToolTip(text)
        if band_height is not None:
            self.fit_height(_scaled(band_height, scale))
        else:
            self.setFixedHeight(max(self.fontMetrics().height() + 3, _scaled(appearance.label_height, scale)))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.text_colour = QColor(appearance.label_text_colour)

    def fit_height(self, height):
        self.setFixedHeight(height)
        font = self.font()
        if self.fontMetrics().height() > height:
            font.setPixelSize(max(1, int(font.pixelSize() * height / self.fontMetrics().height())))
            self.setFont(font)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        # Tint the band towards a background that contrasts with the user's
        # text colour. The leading edge retains the exact saved topic colour.
        base = QColor(contrasting_text_colour(self.text_colour.name()))
        tint = QColor(self.topic_colour)
        tint.setAlpha(85)
        rect = self.contentsRect()
        painter.fillRect(rect, base)
        painter.fillRect(rect, tint)
        if self.continuation:
            return
        painter.fillRect(rect.left(), 0, self.line_thickness + 1, rect.height(), self.topic_colour)
        rect.adjust(self._label_gap + self.line_thickness + 1, 0, -self._label_gap, 0)
        painter.setPen(self.text_colour)
        painter.setFont(self.font())
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, rect.width())
        painter.drawText(rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


def add_label_bands(grid, row, sheet, columns, scale, appearance, prefix="topicSpan"):
    """Split at changes in the ordered label set and at each wrap boundary."""
    runs = [[] for _ in columns]
    for span in sheet.topic_spans:
        first = max(span.start_column, columns.start)
        stop = min(span.end_column + 1, columns.stop)
        for index in range(first, stop):
            runs[index - columns.start].append(span.topic)

    offset = 0
    for topics, group in groupby(runs):
        count = sum(1 for _ in group)
        if topics:
            first = columns.start + offset
            labels = []
            for topic in topics:
                band = TopicBandLabel(topic.title, topic.colour, scale, appearance,
                                      font_size=topic.font_size, band_height=topic.band_height)
                band.continuation = offset > 0 and topic in runs[offset - 1]
                band.setObjectName(f"{prefix}-{topic.id}-{first}-{first + count - 1}")
                labels.append(band)
            widget = labels[0]
            if len(labels) > 1:
                widget = QWidget()
                widget.setObjectName("stackedLabels")
                layout = QVBoxLayout(widget)
                layout.setContentsMargins(0, 0, 0, 0)
                layout.setSpacing(0)
                height = max(band.height() for band in labels)
                widget.setFixedHeight(height)
                widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                widget.setToolTip("\n".join(topic.title for topic in topics))
                for i, band in enumerate(labels):
                    top = round(i * height / len(labels))
                    bottom = round((i + 1) * height / len(labels))
                    band.fit_height(bottom - top)
                    band.setToolTip(widget.toolTip())
                    layout.addWidget(band)
            grid.addWidget(widget, row, offset, 1, count, Qt.AlignmentFlag.AlignBottom)
        offset += count
    return int(any(runs))


def attempt_tooltip(attempt: Attempt) -> str:
    style = ATTEMPT_STYLES[attempt.status]
    timestamp = attempt.timestamp.astimezone().strftime("%d %b %Y, %H:%M")
    note = attempt.note.strip() or "No note"
    return f"{style.label}\nDate: {timestamp}\nNote: {note}"


class SquareButton(QPushButton):
    """Select on click. Reserve double-click for the original detail action."""
    activated = Signal()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setDown(False)
            event.accept()
            self.activated.emit()
            return
        super().mouseDoubleClickEvent(event)


class AttemptStackWidget(QWidget):
    attempt_clicked = Signal(str)
    details_requested = Signal()
    selected = Signal()

    def __init__(
        self,
        column: QuestionColumn,
        scale: float = 1.0,
        parent: QWidget | None = None,
        *,
        appearance: TrackerAppearance = DEFAULT_APPEARANCE,
        refined: bool = False,
    ) -> None:
        super().__init__(parent)
        self.setObjectName(f"attemptStack-{column.question.id}")
        metrics = TrackerMetrics(appearance)
        margin = _scaled(metrics.stack_margin, scale)
        side = _scaled(appearance.question_box_size, scale)
        if refined:
            # Attempts are ordered oldest first. Keep the newest immediately
            # above its predecessors, with a stable height as history grows.
            height = _scaled(appearance.question_box_height or appearance.question_box_size, scale)
            strip = min(_scaled(appearance.attempt_stack_offset, scale), max(1, height // 5))
            gap = round(appearance.history_spacing * scale)
            self.setFixedSize(side + 2 * margin, height + 2 * margin + 3 * (gap + strip))
            square = SquareButton(self)
            square.setGeometry(margin, margin, side, height)
            if column.question.note:
                fold = QLabel(square)
                fold.setObjectName("noteFold")
                fold.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                size = max(3, min(side, height) // 3)
                icon = QPixmap(size, size)
                icon.fill(Qt.GlobalColor.transparent)
                painter = QPainter(icon)
                painter.setPen(Qt.GlobalColor.darkGray)
                painter.setBrush(Qt.GlobalColor.white)
                painter.drawPolygon(QPolygon([QPoint(0, size-1), QPoint(size-1, 0), QPoint(size-1, size-1)]))
                painter.end()
                fold.setPixmap(icon)
                fold.setGeometry(side-size, height-size, size, size)
            bookmark_hint = ""
            if column.bookmarks:
                size = min(_text_pixels(appearance.bookmark_size, scale), side, height)
                ribbon = QLabel(self)
                ribbon.setObjectName("questionBookmarkRibbon")
                ribbon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                pixmap = ribbon_pixmap(column.bookmarks, size, side)
                width = round(pixmap.deviceIndependentSize().width())
                ribbon.setPixmap(pixmap)
                ribbon.setGeometry(self.width() - width, 0, width, size)
                names = ", ".join(item.name for item in column.bookmarks)
                bookmark_hint = f"\nBookmarks: {names}"
                square.setAccessibleDescription(bookmark_hint.strip())
            square.setCursor(Qt.CursorShape.PointingHandCursor)
            square.clicked.connect(self.selected)
            square.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            if not column.attempts:
                square.setObjectName(f"unattemptedButton-{column.question.id}")
                square.setAccessibleName(f"{column.visible_label}, unattempted")
                square.setToolTip(f"{column.visible_label} · Unattempted · Double-click for history" + bookmark_hint)
                square.setStyleSheet(
                    "background: transparent; border: 1px solid #90949c; border-radius: 1px; padding: 0;"
                )
                square.activated.connect(self.details_requested)
                return

            latest = column.attempts[-1].attempt
            self._style_attempt(square, latest, column.visible_label)
            square.setToolTip(column.visible_label + " · " + attempt_tooltip(latest) + "\nDouble-click to edit" + bookmark_hint)
            square.activated.connect(lambda: self.attempt_clicked.emit(latest.id))
            for index, view in enumerate(reversed(column.attempts[-4:-1])):
                button = QPushButton(self)
                self._style_attempt(button, view.attempt, column.visible_label)
                button.setGeometry(margin, margin + height + gap + index * (gap + strip), side, strip)
                button.setToolTip(column.visible_label + " · " + attempt_tooltip(view.attempt) + "\nClick to edit")
                button.clicked.connect(
                    lambda checked=False, aid=view.attempt.id: self.attempt_clicked.emit(aid)
                )
            return

        # The compact tracker in Marking still uses overlapping attempts.
        history_steps = max(0, len(column.attempts) - 1)
        stack_height = appearance.question_box_size + 2 * metrics.stack_margin + history_steps * appearance.attempt_stack_offset
        self.setFixedSize(_scaled(metrics.stack_width, scale), _scaled(stack_height, scale))
        if not column.attempts:
            empty = QPushButton("", self)
            empty.setObjectName(f"unattemptedButton-{column.question.id}")
            empty.setToolTip("Unattempted")
            empty.setGeometry(margin, margin, side, side)
            empty.setStyleSheet("background: white; border: 1px solid #999; color: #555;")
            empty.clicked.connect(self.details_requested)
            return

        for index, attempt_view in enumerate(column.attempts):
            attempt = attempt_view.attempt
            style = ATTEMPT_STYLES[attempt.status]
            button = QPushButton("", self)
            button.setAccessibleName(style.label)
            button.setObjectName(f"attemptButton-{attempt.id}")
            button.setProperty("attemptId", attempt.id)
            offset = metrics.stack_margin + index * appearance.attempt_stack_offset
            button.setGeometry(margin, _scaled(offset, scale), side, side)
            border_width = 3 if attempt_view.is_latest else 1
            button.setStyleSheet(
                f"background: {style.colour}; color: {style.text_colour}; "
                f"border: {border_width}px solid #303030; border-radius: 3px;"
            )
            button.setToolTip(attempt_tooltip(attempt))
            button.clicked.connect(
                lambda checked=False, attempt_id=attempt.id: self.attempt_clicked.emit(attempt_id)
            )
            button.raise_()

    @staticmethod
    def _style_attempt(button, attempt, label):
        style = ATTEMPT_STYLES[attempt.status]
        button.setObjectName(f"attemptButton-{attempt.id}")
        button.setProperty("attemptId", attempt.id)
        button.setAccessibleName(f"{label}, {style.label}")
        button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setStyleSheet(
            f"background: {style.colour}; border: none; border-radius: 0; padding: 0;"
        )


class QuestionCell(QFrame):
    selected = Signal(str)
    attempt_requested = Signal(str, str)
    details_requested = Signal(str)

    def __init__(
        self,
        column: QuestionColumn,
        scale: float = 1.0,
        parent: QWidget | None = None,
        *,
        appearance: TrackerAppearance = DEFAULT_APPEARANCE,
        refined: bool = False,
    ) -> None:
        super().__init__(parent)
        self.column = column
        self._refined = refined
        self._selection_width = _scaled(TRACKER_METRICS.selection_outline_thickness, scale)
        self.setObjectName(f"questionCell-{column.question.id}")
        self.setFixedWidth(_scaled(TrackerMetrics(appearance).cell_width, scale))
        if refined:
            self.setToolTip(f"{column.visible_label} · Double-click for all attempts")
            self.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
            view_attempts = QAction("View Attempts…", self)
            view_attempts.setObjectName("viewQuestionAttemptsAction")
            view_attempts.triggered.connect(
                lambda: self.details_requested.emit(column.question.id)
            )
            self.addAction(view_attempts)

        # Retain the programmatic history action without rendering a leaf label;
        # visible labels live exclusively in the two hierarchy heading rows.
        self.label_button = QPushButton(column.visible_label, self)
        self.label_button.setObjectName(
            f"questionLabelButton-{column.question.id}"
        )
        self.label_button.setToolTip(f"{column.visible_label} — Open attempt history")
        self.label_button.setStyleSheet(
            "QPushButton { color: #202124; background: transparent; border: none; "
            "font-weight: bold; padding: 2px; } "
            "QPushButton:hover { color: #0b57d0; text-decoration: underline; }"
        )
        self.label_button.clicked.connect(
            lambda: self.details_requested.emit(column.question.id)
        )
        self.label_button.hide()

        self.attempt_stack = AttemptStackWidget(column, scale, appearance=appearance, refined=refined)
        self.attempt_stack.selected.connect(lambda: self.selected.emit(column.question.id))
        self.attempt_stack.attempt_clicked.connect(
            lambda attempt_id: self.attempt_requested.emit(
                column.question.id, attempt_id
            )
        )
        self.attempt_stack.details_requested.connect(
            lambda: self.details_requested.emit(column.question.id)
        )

        layout = QVBoxLayout(self)
        margin = _scaled(TRACKER_METRICS.cell_margin, scale)
        layout.setContentsMargins(margin, margin, margin, margin)
        layout.setSpacing(0)
        layout.addWidget(
            self.attempt_stack, alignment=Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter
        )
        self.set_selected(False)

    def set_selected(self, selected: bool) -> None:
        if getattr(self, "is_selected", None) == selected:
            return
        self.is_selected = selected
        border = "2px solid #1267c4" if selected and not self._refined else "2px solid transparent"
        self.setStyleSheet(
            f"QuestionCell {{ border: {border}; background: transparent; "
            "border-radius: 4px; }"
        )
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self._refined or not self.is_selected:
            return
        bounds = self.attempt_stack.findChild(SquareButton).geometry()
        bounds.translate(self.attempt_stack.pos())
        padding = self._selection_width
        inset = (self._selection_width + 1) // 2
        bounds = bounds.adjusted(-padding, -padding, padding, padding).intersected(
            self.rect().adjusted(inset, inset, -inset, -inset)
        )
        painter = QPainter(self)
        pen = QPen(self.palette().color(QPalette.ColorRole.WindowText))
        pen.setWidth(self._selection_width)
        painter.setPen(pen)
        painter.drawRect(bounds)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.selected.emit(self.column.question.id)
            if self._refined:
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.details_requested.emit(self.column.question.id)
        super().mouseDoubleClickEvent(event)


class AttemptEditorDialog(QDialog):
    def __init__(self, attempt: Attempt, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.attempt = attempt
        self.delete_requested = False
        self.setWindowTitle("Edit attempt")

        self.status_combo = QComboBox()
        self.status_combo.setObjectName("attemptStatusCombo")
        for status, style in ATTEMPT_STYLES.items():
            self.status_combo.addItem(swatch(style.colour), style.label, status.value)
        self.status_combo.setCurrentIndex(
            self.status_combo.findData(attempt.status.value)
        )

        self.note_edit = QPlainTextEdit(attempt.note)
        self.note_edit.setObjectName("attemptNoteEdit")
        self.resize(450, 350)
        self.note_edit.setPlaceholderText("Add a note about this attempt")
        self.note_edit.setAccessibleName("Attempt note")
        self.status_combo.setAccessibleName("Status")

        delete_button = QPushButton("Delete attempt")
        delete_button.setObjectName("deleteAttemptButton")
        delete_button.setAutoDefault(False)
        delete_button.clicked.connect(self._request_delete)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        primary(buttons.button(QDialogButtonBox.StandardButton.Save))
        layout = dialog_layout(self, "Edit attempt", attempt.timestamp.astimezone().strftime("%d %b %Y, %H:%M"))
        layout.addWidget(heading("Status"))
        layout.addWidget(self.status_combo)
        layout.addWidget(heading("Attempt note"))
        layout.addWidget(self.note_edit, 1)
        preview = NotePreview()
        preview.setMaximumHeight(90)
        layout.addWidget(preview)

        def update_preview():
            source = self.note()
            preview.setVisible(bool(MATH.search(source)))
            if not preview.isHidden():
                preview.display(source)

        self.note_edit.textChanged.connect(update_preview)
        update_preview()
        layout.addWidget(divider())
        row = QHBoxLayout()
        row.addWidget(delete_button)
        row.addStretch()
        row.addWidget(buttons)
        layout.addLayout(row)

    def selected_status(self) -> AttemptStatus:
        return AttemptStatus(self.status_combo.currentData())

    def note(self) -> str:
        return self.note_edit.toPlainText()

    def _request_delete(self) -> None:
        if (
            QMessageBox.question(
                self,
                "Delete attempt",
                "Delete this attempt? Other attempts will be preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.delete_requested = True
            self.accept()


class QuestionAttemptsDialog(QDialog):
    """Compact history manager for one question's attempts."""

    ATTEMPT_ID_ROLE = int(Qt.ItemDataRole.UserRole)

    def __init__(
        self,
        service: TrackingService,
        undo_stack: QUndoStack,
        question_id: str,
        visible_label: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.undo_stack = undo_stack
        self.question_id = question_id
        self.setWindowTitle(f"Question {visible_label} — attempt history")
        self.resize(720, 380)

        self.attempts_table = QTableWidget(0, 4)
        self.attempts_table.setObjectName("attemptsTable")
        self.attempts_table.verticalHeader().hide()
        self.attempts_table.verticalHeader().setDefaultSectionSize(32)
        self.attempts_table.setShowGrid(False)
        self.attempts_table.setHorizontalHeaderLabels(
            ("Status", "Date", "Note", "Latest")
        )
        self.attempts_table.setSelectionBehavior(
            QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.attempts_table.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.attempts_table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        header = self.attempts_table.horizontalHeader()
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.attempts_table.itemSelectionChanged.connect(
            self._update_action_buttons
        )
        self.attempts_table.itemDoubleClicked.connect(
            lambda _item: self._edit_selected()
        )

        self.edit_button = QPushButton("Edit selected")
        self.edit_button.setObjectName("editSelectedAttemptButton")
        self.edit_button.clicked.connect(self._edit_selected)
        self.delete_button = QPushButton("Delete selected")
        self.delete_button.setObjectName("deleteSelectedAttemptsButton")
        self.delete_button.clicked.connect(self._delete_selected)
        self.select_all_button = QPushButton("Select All")
        self.select_all_button.setObjectName("selectAllAttemptsButton")
        self.select_all_button.clicked.connect(self.attempts_table.selectAll)
        close_button = QPushButton("Close")
        close_button.setObjectName("closeAttemptsButton")
        close_button.clicked.connect(self.accept)

        actions = QHBoxLayout()
        actions.addWidget(self.select_all_button)
        actions.addWidget(self.edit_button)
        actions.addWidget(self.delete_button)
        actions.addStretch()
        actions.addWidget(close_button)

        layout = dialog_layout(self, f"Question {visible_label} · Attempt history")
        self.summary = hint("")
        layout.addWidget(self.summary)
        layout.addWidget(self.attempts_table)
        layout.addLayout(actions)
        for button in (self.delete_button, self.select_all_button, self.edit_button):
            button.setAutoDefault(False)
        close_button.setDefault(True)

        undo_stack.indexChanged.connect(self._reload)
        self._reload()

    def _reload(self, index: int | None = None) -> None:
        del index
        attempts = self.service.attempts_for_question(self.question_id)
        newest = latest_attempt(attempts)
        self.summary.setText(
            f"{len(attempts)} attempt{'s' if len(attempts) != 1 else ''}   ·   Double-click a row to edit it."
            if attempts else "No attempts recorded for this question."
        )
        self.attempts_table.setRowCount(len(attempts))
        for row, attempt in enumerate(reversed(attempts)):
            style = ATTEMPT_STYLES[attempt.status]
            status_item = QTableWidgetItem(style.label)
            status_item.setData(self.ATTEMPT_ID_ROLE, attempt.id)
            status_item.setIcon(swatch(style.colour))
            self.attempts_table.setItem(row, 0, status_item)
            self.attempts_table.setItem(
                row,
                1,
                QTableWidgetItem(
                    attempt.timestamp.astimezone().strftime("%d %b %Y, %H:%M")
                ),
            )
            note = QTableWidgetItem(attempt.note if attempt.note.strip() else "No note")
            note.setToolTip(attempt.note)
            self.attempts_table.setItem(row, 2, note)
            if MATH.search(attempt.note):
                preview = NotePreview()
                preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                preview.setToolTip(attempt.note)
                preview.display(attempt.note)
                self.attempts_table.setCellWidget(row, 2, preview)
                self.attempts_table.setRowHeight(row, 60)
            self.attempts_table.setItem(
                row,
                3,
                QTableWidgetItem(
                    "Yes" if newest is not None and newest.id == attempt.id else ""
                ),
            )
        self._update_action_buttons()

    def _selected_attempts(self) -> tuple[Attempt, ...]:
        rows = sorted(
            index.row()
            for index in self.attempts_table.selectionModel().selectedRows()
        )
        attempts: list[Attempt] = []
        for row in rows:
            item = self.attempts_table.item(row, 0)
            if item is not None:
                attempts.append(
                    self.service.get_attempt(str(item.data(self.ATTEMPT_ID_ROLE)))
                )
        return tuple(attempts)

    def _update_action_buttons(self) -> None:
        selection_count = len(
            self.attempts_table.selectionModel().selectedRows()
        )
        self.edit_button.setEnabled(selection_count == 1)
        self.delete_button.setEnabled(selection_count > 0)
        self.select_all_button.setEnabled(self.attempts_table.rowCount() > 0)

    def _edit_selected(self) -> None:
        attempts = self._selected_attempts()
        if len(attempts) != 1:
            return
        attempt = attempts[0]
        editor = AttemptEditorDialog(attempt, self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        if editor.delete_requested:
            self.undo_stack.push(DeleteAttemptCommand(self.service, attempt))
        elif editor.selected_status() != attempt.status or editor.note() != attempt.note:
            self.undo_stack.push(
                EditAttemptCommand(
                    self.service,
                    attempt,
                    editor.selected_status(),
                    editor.note(),
                )
            )

    def _delete_selected(self) -> None:
        attempts = self._selected_attempts()
        if not attempts:
            return
        noun = "attempt" if len(attempts) == 1 else "attempts"
        if (
            QMessageBox.question(
                self,
                "Delete attempts",
                f"Delete {len(attempts)} selected {noun}?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.undo_stack.push(DeleteAttemptsCommand(self.service, attempts))


class ManagedLibraryTree(QTreeWidget):
    reorder_requested = Signal(str, int)

    def __init__(self) -> None:
        super().__init__()
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)

    def startDrag(self, supported_actions) -> None:
        item = self.currentItem()
        if item is None or item.data(0, Qt.ItemDataRole.UserRole) is None:
            return
        # The service rebuilds the tree after a drop. QAbstractItemView's default
        # launcher would also remove a source row on return from a MoveAction.
        drag = QDrag(self)
        drag.setMimeData(self.model().mimeData(self.selectedIndexes()))
        drag.setPixmap(self.viewport().grab(self.visualItemRect(item)))
        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self.setState(QAbstractItemView.State.NoState)
            self.viewport().update()
            drag.deleteLater()

    def move_relative(
        self, source: QTreeWidgetItem, target: QTreeWidgetItem, *, after: bool
    ) -> bool:
        """The drop handler's single path for same-category reordering."""
        if source is target or source.parent() is None or source.parent() is not target.parent():
            return False
        source_id = source.data(0, Qt.ItemDataRole.UserRole)
        target_id = target.data(0, Qt.ItemDataRole.UserRole)
        if source_id is None or target_id is None:
            return False
        parent = source.parent()
        source_index = parent.indexOfChild(source)
        position = parent.indexOfChild(target) + int(after)
        if source_index < position:
            position -= 1
        self.reorder_requested.emit(str(source_id), position)
        return True

    def dropEvent(self, event) -> None:
        source = self.currentItem()
        target = self.itemAt(event.position().toPoint())
        if event.source() is not self or source is None or target is None:
            event.ignore()
            return
        after = self.dropIndicatorPosition() == QAbstractItemView.DropIndicatorPosition.BelowItem
        if self.move_relative(source, target, after=after):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()


class TrackerScreen(QWidget):
    QUESTION_SET_ID_ROLE = int(Qt.ItemDataRole.UserRole)
    SETUP_STATE_ROLE = QUESTION_SET_ID_ROLE + 1
    YEAR_NAME_ROLE = SETUP_STATE_ROLE + 1
    MODULE_NAME_ROLE = YEAR_NAME_ROLE + 1

    def __init__(
        self,
        service: TrackingService,
        library_service: LibraryService,
        undo_stack: QUndoStack,
        *,
        on_back: Callable[[], None] | None = None,
        on_open_marking: Callable[[str, str | None], None] | None = None,
        initial_question_set_id: str | None = None,
        preferences: UiPreferences | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.library_service = library_service
        self.undo_stack = undo_stack
        self.on_back = on_back
        self.on_open_marking = on_open_marking
        self.current_question_set_id: str | None = None
        self.selection = QuestionSelection()
        self.selected_question_id: str | None = None
        self.snapshot: TrackerSnapshot | None = None
        self.module_snapshot: ModuleTrackerSnapshot | None = None
        self.question_cells: dict[str, QuestionCell] = {}
        self.hierarchy_headings: dict[str, HierarchyHeadingLabel] = {}
        self.question_set_by_question: dict[str, str] = {}
        self.status_buttons: dict[AttemptStatus, QPushButton] = {}
        self._shortcuts: list[QShortcut] = []
        self.preferences = preferences or UiPreferences()
        self.zoom_percent = self.preferences.tracker_zoom()
        self.appearance = load_tracker_appearance()
        self._scroll_revision = 0
        self._attempt_history_open = False
        self._attempt_history_refresh_pending = False
        self.bookmark_filter_type_id: str | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        back_button = QPushButton("Back to Home")
        back_button.setObjectName("backToHomeButton")
        back_button.setEnabled(on_back is not None)
        if on_back is not None:
            back_button.clicked.connect(on_back)

        self.undo_button = QPushButton("Undo")
        self.undo_button.setObjectName("undoButton")
        self.undo_button.clicked.connect(undo_stack.undo)
        self.undo_button.setEnabled(undo_stack.canUndo())
        self.redo_button = QPushButton("Redo")
        self.redo_button.setObjectName("redoButton")
        self.redo_button.clicked.connect(undo_stack.redo)
        self.redo_button.setEnabled(undo_stack.canRedo())
        undo_stack.canUndoChanged.connect(self.undo_button.setEnabled)
        undo_stack.canRedoChanged.connect(self.redo_button.setEnabled)
        undo_stack.indexChanged.connect(self._undo_stack_changed)

        self.appearance_button = QPushButton("Appearance…")
        self.appearance_button.setObjectName("trackerAppearanceButton")
        self.appearance_button.clicked.connect(self._open_appearance)

        self.toolbar = QFrame(self)
        self.toolbar.setObjectName("markingToolbar")
        self.toolbar.setStyleSheet("""
            QFrame#markingToolbar {
                background: palette(button); border: 1px solid palette(mid); border-radius: 9px;
            }
            #markingToolbar QPushButton, #markingToolbar QToolButton {
                background: transparent; border: 1px solid transparent;
                border-radius: 4px; padding: 4px 6px;
            }
            #markingToolbar QPushButton:hover, #markingToolbar QToolButton:hover {
                background: palette(highlight);
            }
            #markingToolbar QLabel { font-weight: 600; }
        """)
        shadow = QGraphicsDropShadowEffect(self.toolbar)
        shadow.setColor(QColor(0, 0, 0, 42))
        shadow.setBlurRadius(16)
        shadow.setOffset(0, 3)
        self.toolbar.setGraphicsEffect(shadow)
        selected_controls = QHBoxLayout(self.toolbar)
        selected_controls.setContentsMargins(10, 7, 10, 7)
        selected_controls.setSpacing(5)
        self.selection_label = QLabel()
        self.selection_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.selection_label.setMinimumWidth(42)
        self.selection_label.setMaximumWidth(100)
        self.selection_label.setTextFormat(Qt.TextFormat.PlainText)
        selected_controls.addWidget(self.selection_label)
        for shortcut, status in STATUS_SHORTCUTS.items():
            style = ATTEMPT_STYLES[status]
            button = QPushButton(shortcut)
            button.setObjectName(f"mark{status.value.title().replace('_', '')}Button")
            button.setAccessibleName(style.label)
            button.setToolTip(f"{style.label} ({shortcut})")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(28, 28)
            button.setStyleSheet(
                f"QPushButton {{ background: {style.colour}; color: {style.text_colour}; "
                "font-weight: 600; padding: 0; border: 1px solid transparent; border-radius: 4px; }"
                "QPushButton:hover, QPushButton:focus { border-color: palette(window-text); }"
            )
            button.clicked.connect(
                lambda checked=False, selected_status=status: self.mark_selected(selected_status)
            )
            self.status_buttons[status] = button
            selected_controls.addWidget(button)

        self.bookmark_button = BookmarkButton()
        self.bookmark_button.setObjectName("selectedBookmarkButton")
        self.bookmark_button.clicked.connect(
            lambda: self._toggle_bookmark(self.selected_question_id)
            if self.selected_question_id is not None else None
        )
        self.label_button = label_button(self)
        self.note_button = QPushButton("Note")
        self.note_button.setObjectName("selectedQuestionNoteButton")
        self.note_button.clicked.connect(
            lambda: self.question_note.edit()
            if self.selected_question_id is not None else None
        )
        selected_controls.addSpacing(4)
        selected_controls.addWidget(self.bookmark_button)
        selected_controls.addWidget(self.label_button)
        selected_controls.addWidget(self.note_button)
        self.history_button = QPushButton("History")
        self.history_button.setToolTip("View, edit or delete attempts for the selected question")
        self.history_button.clicked.connect(
            lambda: self._open_question_attempts(self.selected_question_id)
            if self.selected_question_id is not None else None
        )
        selected_controls.addWidget(self.history_button)
        self.navigation_tree: ManagedLibraryTree | None = None
        self.sheet_browser: QDialog | None = None

        self.title_label = NameLabel("Select a ready question set")
        self.title_label.setObjectName("trackerTitleLabel")
        self.title_label.setStyleSheet("font-size: 18px; font-weight: bold;")
        self.edit_questions_button = QPushButton("Edit Questions")
        self.edit_questions_button.setObjectName("editQuestionsButton")
        self.edit_questions_button.clicked.connect(self._edit_questions)
        self.open_marking_button = QPushButton("Open Marking")
        self.open_marking_button.setObjectName("openMarkingButton")
        self.open_marking_button.setEnabled(False)
        self.open_marking_button.clicked.connect(self._open_marking)
        self.zoom_out_button = QPushButton("−")
        self.zoom_out_button.setObjectName("zoomOutButton")
        self.zoom_out_button.setToolTip("Zoom out")
        self.zoom_out_button.clicked.connect(lambda: self.change_zoom(-ZOOM_STEP))
        self.zoom_label = QLabel(f"{self.zoom_percent}%")
        self.zoom_label.setObjectName("zoomLabel")
        self.zoom_label.setMinimumWidth(44)
        self.zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_in_button = QPushButton("+")
        self.zoom_in_button.setObjectName("zoomInButton")
        self.zoom_in_button.setToolTip("Zoom in")
        self.zoom_in_button.clicked.connect(lambda: self.change_zoom(ZOOM_STEP))
        self.zoom_out_button.setEnabled(self.zoom_percent > MIN_ZOOM_PERCENT)
        self.zoom_in_button.setEnabled(self.zoom_percent < MAX_ZOOM_PERCENT)
        # MainWindow owns the menu entries. Preserve their existing command
        # targets and shortcuts without duplicating them in the workspace.
        for control in (self.zoom_in_button, self.zoom_out_button, self.zoom_label,
                        self.appearance_button, self.undo_button, self.redo_button):
            control.setParent(self)
            control.hide()
        tracker_header = QHBoxLayout()
        tracker_header.setContentsMargins(14, 7, 14, 4)
        tracker_header.setSpacing(8)
        self.tracker_header = tracker_header
        self.back_button = back_button
        titles = QHBoxLayout()
        titles.addWidget(back_button)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        titles.addWidget(self.title_label, 1)
        tracker_header.addLayout(titles, 1)
        actions = QHBoxLayout()
        tracker_header.addLayout(actions)
        self.bookmark_filter_combo = QComboBox()
        self.bookmark_filter_combo.setObjectName("bookmarkFilterCombo")
        self.bookmark_filter_combo.setAccessibleName("Filter by bookmark")
        self.bookmark_filter_combo.setMaximumWidth(210)
        self.bookmark_filter_combo.currentIndexChanged.connect(self._bookmark_filter_changed)
        self.bookmark_filter_combo.setMinimumWidth(112)
        actions.addWidget(self.bookmark_filter_combo, 1)
        self.tab_layout = self.column_board = None
        self.sync_columns = False
        self.tabs_button = QPushButton("Tabs")
        tabs_menu = QMenu(self.tabs_button)
        tabs_menu.aboutToShow.connect(lambda: self.column_board.populate(tabs_menu))
        self.tabs_button.setMenu(tabs_menu)
        self.tabs_button.hide()
        actions.addWidget(self.tabs_button)
        self.autofit_button = QPushButton("Autofit")
        self.autofit_button.setObjectName("trackerAutofit")
        self.autofit_button.setCheckable(True)
        self.autofit_button.setChecked(self.preferences.settings.value("ui/v1/tracker/autofit", False, type=bool))
        self.autofit_button.setToolTip("Fit tabs to the available width. Drag a divider to return to manual widths.")
        self.autofit_button.toggled.connect(self._autofit_changed)
        self.autofit_button.hide()
        actions.addWidget(self.autofit_button)
        actions.addWidget(self.edit_questions_button)
        actions.addWidget(self.open_marking_button)

        self.tracker_scroll = QScrollArea()
        self.tracker_scroll.setObjectName("trackerScrollArea")
        self.tracker_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.tracker_scroll.setWidgetResizable(True)
        self.tracker_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.empty_label = QLabel("Choose a module from Home or a question set from the library.")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.tracker_scroll.setWidget(self.empty_label)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addLayout(tracker_header)
        layout.addWidget(self.tracker_scroll, 1)

        self._capacity = 0
        self._reflow_timer = QTimer(self)
        self._reflow_timer.setSingleShot(True)
        self._reflow_timer.timeout.connect(self._reflow)
        self.tracker_scroll.viewport().installEventFilter(self)
        self.toolbar.installEventFilter(self)
        self.toolbar.raise_()

        self.question_note = QuestionNote(self, lambda: self.question_cells, self._reveal_selection)
        self._install_shortcuts()
        install_bookmark_menu(self.bookmark_button, service, undo_stack,
                              lambda: self.selection.ids, self.refresh_current)
        self._set_marking_enabled(False)
        self._populate_bookmark_filter()
        if initial_question_set_id is not None:
            self.load_question_set(initial_question_set_id)

    def load_question_set(self, question_set_id: str) -> None:
        question_set = self.service.get_question_set(question_set_id)
        if question_set.setup_state is SetupState.NEEDS_SETUP:
            self._open_setup(question_set_id)
            return
        if self.module_snapshot is not None:
            existing = next((s for s in self.module_snapshot.question_sets
                             if s.question_set.id == question_set_id), None)
            if existing is not None and existing.columns:
                self.select_question(existing.columns[0].question.id, reveal=True)
                return
        changed_set = question_set_id != self.current_question_set_id
        self.current_question_set_id = question_set_id
        if changed_set:
            self.selected_question_id = None
        self.refresh_current(preferred_question_set_id=question_set_id)
        if self.selected_question_id is not None:
            self.select_question(self.selected_question_id, reveal=True)

    def refresh_current(
        self, *, preferred_question_set_id: str | None = None
    ) -> None:
        if self.current_question_set_id is None:
            return
        self._populate_bookmark_filter()
        module_snapshot = build_module_tracker_snapshot(
            self.service,
            self.library_service,
            self.current_question_set_id,
        )
        module = module_snapshot.module
        self.tab_layout = TrackerTabs(self.service.database, module) if module else None
        if self.tab_layout:
            order = {t.id: i for i, t in enumerate(self.tab_layout.tabs)}
            sheets = sorted(module_snapshot.question_sets,
                            key=lambda s: order[self.tab_layout.target(s.question_set)])
            module_snapshot = ModuleTrackerSnapshot(module, tuple(sheets))
        module_snapshot = self._filtered_snapshot(module_snapshot)
        self.module_snapshot = module_snapshot
        leaf_ids = [column.question.id for column in module_snapshot.columns]
        selection_changed = self.selected_question_id not in leaf_ids
        if selection_changed:
            preferred_id = preferred_question_set_id or self.current_question_set_id
            preferred_snapshot = next(
                (
                    snapshot
                    for snapshot in module_snapshot.question_sets
                    if snapshot.question_set.id == preferred_id
                ),
                None,
            )
            preferred_columns = (
                preferred_snapshot.columns if preferred_snapshot is not None else ()
            )
            self.selected_question_id = (
                preferred_columns[0].question.id
                if preferred_columns
                else (leaf_ids[0] if leaf_ids else None)
            )
        self.snapshot = self._snapshot_for_question(self.selected_question_id)
        if self.snapshot is None and module_snapshot.question_sets:
            self.snapshot = module_snapshot.question_sets[0]
        self._render_snapshot(module_snapshot)
        if selection_changed and self.selected_question_id is not None:
            self.select_question(self.selected_question_id, reveal=True)

    def select_question(self, question_id: str, reveal: bool = False, *,
                        modifiers=Qt.KeyboardModifier.NoModifier, restore=False) -> None:
        if question_id not in self.question_cells:
            return
        if not restore:
            self.question_note.finish()
        sheet = self._snapshot_for_question(question_id)
        question_id = self.selection.choose(question_id, sheet, self.question_cells,
                                            modifiers, restore=restore)
        self.selected_question_id = question_id
        question_set_id = self.question_set_by_question.get(question_id)
        if question_set_id is not None:
            self.current_question_set_id = question_set_id
        self.snapshot = self._snapshot_for_question(question_id)
        cell = self.question_cells[question_id]
        cell.set_selected(True)
        self._set_marking_enabled(True)
        question = cell.column.question
        self.selection_label.setText(self.selection.caption(cell.column.visible_label))
        self.history_button.setEnabled(len(self.selection.ids) == 1)
        self.history_button.setVisible(len(self.selection.ids) == 1)
        self.selection_label.setToolTip(f"{self.snapshot.question_set.display_name} · {cell.column.visible_label}")
        self.bookmark_button.refresh_state()
        self.note_button.setText("Note ●" if question.note else "Note")
        self.question_note.select(question)
        self._position_toolbar()
        if reveal:
            self._scroll_revision += 1
            revision = self._scroll_revision

            def reveal_selected() -> None:
                if revision == self._scroll_revision and question_id in self.question_cells:
                    self._reveal_selection()

            reveal_selected()
            QTimer.singleShot(0, self, reveal_selected)
        if not text_entry_has_focus():
            self.setFocus(Qt.FocusReason.OtherFocusReason)

    def navigate(self, offset: int) -> None:
        if self.snapshot is None:
            return
        target = adjacent_leaf_id(self.snapshot, self.selected_question_id, offset)
        if target is not None:
            self.select_question(target, reveal=True)

    def navigate_vertical(self, offset: int) -> None:
        if self.module_snapshot is None or self.snapshot is None:
            return
        sheets = [s for s in self.module_snapshot.question_sets if s.columns]
        current = next((i for i, s in enumerate(sheets)
                        if s.question_set.id == self.current_question_set_id), None)
        if current is None or not 0 <= current + offset < len(sheets):
            return
        index = next((i for i, c in enumerate(self.snapshot.columns)
                      if c.question.id == self.selected_question_id), 0)
        destination = sheets[current + offset]
        self.select_question(
            destination.columns[min(index, len(destination.columns) - 1)].question.id,
            reveal=True,
        )

    def change_zoom(self, offset: int) -> None:
        new_zoom = max(
            MIN_ZOOM_PERCENT,
            min(MAX_ZOOM_PERCENT, self.zoom_percent + offset),
        )
        if new_zoom == self.zoom_percent:
            return
        self.zoom_percent = new_zoom
        self.preferences.save_tracker_zoom(new_zoom)
        self.zoom_label.setText(f"{new_zoom}%")
        self.zoom_out_button.setEnabled(new_zoom > MIN_ZOOM_PERCENT)
        self.zoom_in_button.setEnabled(new_zoom < MAX_ZOOM_PERCENT)
        if self.module_snapshot is not None:
            self._render_snapshot(self.module_snapshot)
            if self.selected_question_id is not None:
                self.select_question(self.selected_question_id, reveal=True, restore=True)

    def mark_selected(self, status: AttemptStatus, *, advance: bool = False) -> None:
        if self.selected_question_id is None:
            return
        ids = self.selection.ids
        push_group(self.undo_stack, f"Mark {len(ids)} questions", [
            AddAttemptCommand(self.service, key, status) for key in ids
        ])
        if advance and len(ids) == 1:
            self.navigate(1)

    def keyPressEvent(self, event) -> None:
        if text_entry_has_focus():
            super().keyPressEvent(event)
            return
        if event.modifiers() == Qt.KeyboardModifier.ControlModifier:
            if event.key() == Qt.Key.Key_Z:
                self.undo_stack.undo()
                event.accept()
                return
            if event.key() == Qt.Key.Key_Y:
                self.undo_stack.redo()
                event.accept()
                return
        if event.modifiers() == Qt.KeyboardModifier.NoModifier:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                self.navigate_vertical(-1 if event.key() == Qt.Key.Key_Up else 1)
                event.accept()
                return
            if event.key() == Qt.Key.Key_Left:
                self.navigate(-1)
                event.accept()
                return
            if event.key() == Qt.Key.Key_Right:
                self.navigate(1)
                event.accept()
                return
            status = STATUS_SHORTCUTS.get(event.text())
            if status is not None:
                self.mark_selected(status, advance=True)
                event.accept()
                return
        if not self.question_note.start_typing(event):
            super().keyPressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        available = self.width()
        if not self.back_button.isHidden():
            available -= self.back_button.sizeHint().width()
        self.tracker_header.setDirection(
            QHBoxLayout.Direction.TopToBottom if available < 760 else QHBoxLayout.Direction.LeftToRight
        )

    def showEvent(self, event) -> None:
        super().showEvent(event)
        QTimer.singleShot(0, self, self._focus_tracker_if_safe)

    def eventFilter(self, watched, event):
        if (event.type() == QEvent.Type.MouseButtonPress
                and watched.objectName() == "trackerColumnsWidget"
                and event.button() == Qt.MouseButton.LeftButton
                and watched.childAt(event.position().toPoint()) is None):
            self.question_note.finish()
            for key in self.selection.ids:
                if key in self.question_cells:
                    self.question_cells[key].set_selected(False)
            self.selection.clear()
            self.selected_question_id = None
            self.question_note.hide()
            self.question_note.follow.stop()
            self._set_marking_enabled(False)
            return True
        if watched is self.tracker_scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._position_toolbar()
            self._reflow_timer.start(0)
        elif watched is self.toolbar and event.type() == QEvent.Type.LayoutRequest:
            self._position_toolbar()
        return super().eventFilter(watched, event)

    def _position_toolbar(self):
        viewport = self.tracker_scroll.viewport()
        required = (self.toolbar.sizeHint().width() - self.bookmark_button.sizeHint().width()
                    + self.bookmark_button.fontMetrics().horizontalAdvance("★ Other bookmarks") + 44)
        self.bookmark_button.set_compact(self.isVisible() and viewport.width() < required)
        self.toolbar.adjustSize()
        origin = viewport.mapTo(self, viewport.rect().topLeft())
        x = (viewport.width() - self.toolbar.width()) // 2
        y = viewport.height() - self.toolbar.height() - 14
        self.toolbar.move(origin.x() + max(0, x), origin.y() + max(0, y))

    def _reveal_selection(self):
        cell = self.question_cells.get(self.selected_question_id)
        if cell is None:
            return
        area = self.tracker_scroll
        if self.column_board:
            area.ensureWidgetVisible(cell, 18, 0)
            area = self.column_board.scrolls[self.tab_layout.target(self.snapshot.question_set)]
        viewport = area.viewport()
        # The floating toolbar covers the bottom of the viewport. Include
        # this area in the scroll calculation, even for the very last leaf.
        top = cell.mapTo(viewport, cell.rect().topLeft()).y()
        limit = viewport.height() - self.toolbar.height() - 26
        bar = area.verticalScrollBar()
        if top < 22:
            bar.setValue(bar.value() + top - 22)
        elif top + cell.height() > limit:
            bar.setValue(bar.value() + top + cell.height() - limit)

    def _row_capacity(self):
        scale = self.zoom_percent / 100
        metrics = TrackerMetrics(self.appearance)
        gap = round(metrics.horizontal_spacing * scale)
        pitch = _scaled(metrics.cell_width, scale) + gap
        # Reserve the scrollbar even when hidden so wrapping can't toggle
        # the scrollbar on and off near a row boundary.
        width = self.tracker_scroll.maximumViewportSize().width()
        if not self.tracker_scroll.isVisible():
            width = self.window().width()
        width -= self.tracker_scroll.verticalScrollBar().sizeHint().width()
        return max(1, (width - 2 * self.appearance.tab_padding + gap) // pitch)

    def _autofit_changed(self, enabled):
        self.preferences.settings.setValue("ui/v1/tracker/autofit", enabled)
        if self.column_board:
            self.column_board.apply_widths()

    def _reflow(self):
        if self.module_snapshot is None or self._attempt_history_open:
            return
        if self.column_board:
            if self.autofit_button.isChecked():
                self.column_board.apply_widths()
            self._position_toolbar()
            return
        capacity = self._row_capacity()
        if capacity != self._capacity:
            widest = max((len(s.columns) for s in self.module_snapshot.question_sets), default=0)
            if min(capacity, self._capacity) < widest:
                self._render_snapshot(self.module_snapshot)
            else:
                self._capacity = capacity
        self._position_toolbar()
        self._scroll_revision += 1
        self._reveal_selection()

    def _focus_tracker_if_safe(self) -> None:
        if not text_entry_has_focus():
            self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

    def _render_snapshot(self, snapshot: ModuleTrackerSnapshot) -> None:
        vertical_position = self.tracker_scroll.verticalScrollBar().value()
        title = snapshot.module.module_name if snapshot.module else "Question Tracker"
        self.title_label.set_name(title)
        complete_count = sum(item.progress.complete for item in snapshot.question_sets)
        mastered_count = sum(item.progress.mastered for item in snapshot.question_sets)
        set_count = len(snapshot.question_sets)
        self.title_label.setToolTip(
            f"{title}\nAttempted: {snapshot.attempted_count} / {len(snapshot.columns)}\n"
            f"Complete sets: {complete_count} / {set_count}\nMastered sets: {mastered_count} / {set_count}"
        )
        self.edit_questions_button.setEnabled(bool(snapshot.question_sets))
        self._set_marking_enabled(bool(snapshot.columns))
        self.linked_sheets = self.library_service.linked_sheet_ids()
        self._capacity = self._row_capacity()
        scale = self.zoom_percent / 100
        metrics = TrackerMetrics(self.appearance)
        self.question_cells = {}
        self.hierarchy_headings = {}
        self.question_set_by_question = {}
        positions = {}
        horizontal = 0
        if self.column_board and self.tab_layout and self.column_board.model.key == self.tab_layout.key:
            positions = {k: area.verticalScrollBar().value()
                         for k, area in self.column_board.scrolls.items()}
            horizontal = self.tracker_scroll.horizontalScrollBar().value()
        self.tabs_button.setVisible(self.tab_layout is not None)
        self.autofit_button.setVisible(self.tab_layout is not None)
        off = Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        auto = Qt.ScrollBarPolicy.ScrollBarAsNeeded
        self.tracker_scroll.setHorizontalScrollBarPolicy(auto if self.tab_layout else off)
        self.tracker_scroll.setVerticalScrollBarPolicy(off if self.tab_layout else auto)
        if self.tab_layout:
            pitch = _scaled(metrics.cell_width, scale) + round(metrics.horizontal_spacing * scale)
            content = self.column_board = TrackerColumns(self, snapshot, pitch, self.appearance.tab_padding)
        else:
            self.column_board = None
            content = self._sheet_grid(snapshot.question_sets, self._capacity)
        # A double-click may edit an attempt and refresh this grid before
        # Qt has finished dispatching the event to the originating button.
        old = self.tracker_scroll.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        self.tracker_scroll.setWidget(content)
        self.toolbar.raise_()
        if self.selected_question_id in self.question_cells:
            self.select_question(self.selected_question_id, restore=True)
        self._restore_scroll_position(vertical_position, horizontal, positions)

    def _sheet_grid(self, sheets, capacity, board=None):
        scale = self.zoom_percent / 100
        metrics = TrackerMetrics(self.appearance)
        content = QWidget()
        content.setObjectName("trackerColumnsWidget")
        content.installEventFilter(self)
        grid = QGridLayout(content)
        grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        grid.setHorizontalSpacing(round(metrics.horizontal_spacing * scale))
        grid.setVerticalSpacing(round(scale))
        grid.setContentsMargins(self.appearance.tab_padding, 4, self.appearance.tab_padding, self.toolbar.sizeHint().height() + 34)
        sections = []
        widest = 1
        for sheet in sheets:
            if self.bookmark_filter_type_id and not sheet.columns:
                continue
            rows = wrapped_question_rows(sheet, capacity)
            widest = max(widest, max(map(len, rows), default=1))
            sections.append((sheet, rows))

        # A final stretch column takes all remaining width. Each question
        # column has exactly the same pitch, including under a long topic.
        grid.setColumnStretch(widest, 1)
        for index in range(widest):
            grid.setColumnMinimumWidth(index, _scaled(metrics.cell_width, scale))
        row = 0
        previous_kind = None
        for sheet, rows in sections:
            kind = sheet.question_set.kind
            if board is None and kind != previous_kind:
                heading = QLabel("Problem Sheets" if kind is QuestionSetKind.PROBLEM_SHEET else "Past Papers")
                heading.setObjectName("trackerCategory")
                heading.setStyleSheet(
                    "font-size: 16px; font-weight: 600; padding: 4px 0 3px 0; "
                    "border: none; border-bottom: 1px solid palette(mid);"
                )
                grid.addWidget(heading, row, 0, 1, widest + 1)
                row += 1
                previous_kind = kind
            grid.addWidget(self._section_header(sheet, board), row, 0, 1, widest + 1)
            row += 1
            for index, columns in enumerate(rows):
                if index and self.appearance.wrapped_row_spacing:
                    grid.setRowMinimumHeight(row, round(self.appearance.wrapped_row_spacing * scale))
                    row += 1
                row = self._render_row(grid, row, sheet, columns, scale)
            if not rows:
                grid.addWidget(QLabel("No questions yet."), row, 0, 1, widest + 1)
                row += 1
            grid.setRowMinimumHeight(row, round(self.appearance.sheet_spacing * scale))
            row += 1
        if not sections:
            hint = ("No questions match this bookmark filter." if self.bookmark_filter_type_id
                    else "No sheets yet." if board else "No ready question sets in this module.")
            message = QLabel(hint)
            message.setWordWrap(True)
            message.setStyleSheet("color: palette(placeholder-text);")
            grid.addWidget(message, row, 0, 1, widest + 1)
        return content

    def _render_row(self, grid, row, sheet, columns, scale):
        """Clip label runs and hierarchy spans to this row of visible leaves."""
        start, stop = columns.start, columns.stop
        row += add_label_bands(grid, row, sheet, columns, scale, self.appearance)
        # Only grandchildren need a letter row. Keep standalone root numbers.
        depth = 2 if any(sheet.columns[i].depth == 2 for i in columns) else 1
        for index in columns:
            column = sheet.columns[index]
            cell = QuestionCell(column, scale, appearance=self.appearance, refined=True)
            cell.selected.connect(lambda qid: self.select_question(
                qid, reveal=True, modifiers=QApplication.keyboardModifiers()))
            cell.attempt_requested.connect(self._attempt_requested)
            cell.details_requested.connect(self._open_question_attempts)
            grid.addWidget(cell, row + depth, index - start, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            self.question_cells[column.question.id] = cell
            self.question_set_by_question[column.question.id] = sheet.question_set.id

        for span in sheet.hierarchy_headings:
            if span.depth and span.is_leaf:
                continue
            first = max(span.start_column, start)
            last = min(span.end_column, stop - 1)
            if first > last:
                continue
            label = HierarchyHeadingLabel(span.question.local_label, self.appearance, scale, level=span.depth)
            prefix = "hierarchyHeading" if span.is_leaf else "parentSpan"
            label.setObjectName(f"{prefix}-{span.question.id}")
            label.setToolTip(span.visible_label)
            # Standalone numbers belong directly above their square, even beside
            # a deeper family that needs both heading rows.
            heading_row = depth - 1 if span.is_leaf else span.depth
            grid.addWidget(label, row + heading_row, first - start, 1, last - first + 1)
            label.set_leaf_span(
                self.question_cells[sheet.columns[first].question.id],
                self.question_cells[sheet.columns[last].question.id],
            )
            self.hierarchy_headings.setdefault(span.question.id, label)
        return row + depth + 1

    def _open_appearance(self) -> None:
        dialog = TrackerAppearanceDialog(self)
        # Keep the first sheet visible while adjusting sliders on wide screens.
        dialog.adjustSize()
        if self.width() > dialog.width() + 320:
            origin = self.mapToGlobal(self.rect().topRight())
            bounds = self.screen().availableGeometry()
            dialog.move(min(origin.x(), bounds.right()) - dialog.width() - 18,
                        max(bounds.top() + 36, min(origin.y() + 12, bounds.bottom() - dialog.height() - 12)))
        dialog.appearance_previewed.connect(self._apply_appearance)
        dialog.appearance_applied.connect(self._apply_appearance)
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def _apply_appearance(self, appearance: TrackerAppearance) -> None:
        if self.appearance == appearance:
            return
        self.appearance = appearance
        if self.module_snapshot is not None:
            self._render_snapshot(self.module_snapshot)

    def _populate_bookmark_filter(self) -> None:
        current = self.bookmark_filter_type_id
        self.bookmark_filter_combo.blockSignals(True)
        self.bookmark_filter_combo.clear()
        self.bookmark_filter_combo.addItem("All Questions", None)
        self.bookmark_filter_combo.addItem("All Bookmarked", "*")
        for bookmark_type in self.service.list_bookmark_types():
            self.bookmark_filter_combo.addItem(bookmark_icon(bookmark_type), bookmark_type.name, bookmark_type.id)
        index = self.bookmark_filter_combo.findData(current)
        if index < 0:
            self.bookmark_filter_type_id = None
            index = 0
        self.bookmark_filter_combo.setCurrentIndex(index)
        self.bookmark_filter_combo.blockSignals(False)

    def _bookmark_filter_changed(self) -> None:
        self.bookmark_filter_type_id = self.bookmark_filter_combo.currentData()
        self.refresh_current()

    def _filtered_snapshot(self, snapshot: ModuleTrackerSnapshot) -> ModuleTrackerSnapshot:
        filter_id = self.bookmark_filter_type_id
        if filter_id is None:
            return snapshot
        visible = {
            question.id for question in self.service.list_bookmarked_questions(
                None if filter_id == "*" else filter_id
            )
        }
        filtered_sets = []
        for item in snapshot.question_sets:
            old_indexes = [
                index for index, column in enumerate(item.columns)
                if column.question.id in visible
            ]
            index_map = {old: new for new, old in enumerate(old_indexes)}
            columns = tuple(item.columns[index] for index in old_indexes)
            topic_spans = []
            for span in item.topic_spans:
                mapped = [
                    index_map[index]
                    for index in range(span.start_column, span.end_column + 1)
                    if index in index_map
                ]
                for start, end in _contiguous_runs(mapped):
                    topic_spans.append(type(span)(span.topic, start, end))
            headings = []
            for span in item.hierarchy_headings:
                mapped = [
                    index_map[index]
                    for index in range(span.start_column, span.end_column + 1)
                    if index in index_map
                ]
                if mapped:
                    headings.append(type(span)(
                        span.question, span.visible_label, span.depth,
                        min(mapped), max(mapped), span.is_leaf,
                    ))
            filtered_sets.append(type(item)(
                item.question_set, columns, tuple(topic_spans), tuple(headings),
                item.heading_row_count if columns else 0,
                sum(bool(column.attempts) for column in columns), item.progress,
            ))
        return ModuleTrackerSnapshot(snapshot.module, tuple(filtered_sets))

    def _section_header(self, snapshot: TrackerSnapshot, board) -> QWidget:
        question_set = snapshot.question_set
        header = QWidget()
        header.setObjectName(f"questionSetSection-{question_set.id}")
        layout = QHBoxLayout(header)
        layout.setContentsMargins(0, 2, 0, 1)
        title = NameButton(question_set.display_name)
        title.setObjectName(f"questionSetHeading-{question_set.id}")
        title.setToolTip(f"Open {question_set.display_name} in Marking\n{question_set.general_note}".strip())
        title.setCursor(Qt.CursorShape.PointingHandCursor)
        title.setStyleSheet(
            f"QPushButton {{ font-weight: 600; font-size: {self.appearance.sheet_title_size}px; text-align: left; "
            "border: none; padding: 2px 0; background: transparent; }"
            "QPushButton:hover, QPushButton:focus { text-decoration: underline; }"
        )
        title.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        title.setMinimumWidth(1)
        title.setEnabled(self.on_open_marking is not None or board is not None)
        if board:
            board.sheet_menu(title, question_set)
            title.setToolTip(title.toolTip() + "\nRight-click to move to another tab")
        title.clicked.connect(lambda: self._open_section_marking(question_set.id))
        layout.addWidget(title)
        if question_set.id in self.linked_sheets:
            link = QPushButton()
            link.setObjectName(f"sheetLinks-{question_set.id}")
            link.setFixedSize(22, 22)
            link.setIcon(_icon("Link", self.palette().text().color().name()))
            link.setStyleSheet("QPushButton { border: none; padding: 0; } QPushButton:hover { background: palette(mid); }")
            link.setToolTip("Manage linked solutions")
            link.setAccessibleName("Manage linked solutions")
            link.clicked.connect(lambda: self._edit_links(question_set.id))
            layout.addWidget(link)
        layout.addWidget(SheetNote(question_set, self), 1)
        title.setMaximumWidth(title.sizeHint().width() + 4)
        layout.setStretch(0, 2)
        progress = QLabel(f"{snapshot.attempted_count} / {len(snapshot.columns)}")
        progress.setObjectName(f"questionSetProgress-{question_set.id}")
        progress.setStyleSheet("color: palette(placeholder-text); font-size: 12px;")
        progress.setToolTip(
            f"Attempted {snapshot.attempted_count}/{len(snapshot.columns)}   "
            f"{'Complete' if snapshot.progress.complete else 'Incomplete'}   "
            f"{'Mastered' if snapshot.progress.mastered else 'Not Mastered'}"
        )
        layout.addWidget(progress)
        return header

    def _edit_links(self, sheet_id):
        ReferenceDialog(self.library_service, sheet_id, self).exec()
        self.refresh_current()

    def _open_section_marking(self, question_set_id: str) -> None:
        if self.on_open_marking is None or self.module_snapshot is None:
            return
        snapshot = next((item for item in self.module_snapshot.question_sets
                         if item.question_set.id == question_set_id), None)
        if snapshot is None:
            return
        ids = [column.question.id for column in snapshot.columns]
        selected = self.selected_question_id if self.selected_question_id in ids else next(iter(ids), None)
        self.on_open_marking(question_set_id, selected)

    def _restore_scroll_position(self, vertical_position, horizontal, positions) -> None:
        self._scroll_revision += 1
        revision = self._scroll_revision

        def restore() -> None:
            if revision != self._scroll_revision:
                return
            if self.column_board:
                self.tracker_scroll.horizontalScrollBar().setValue(horizontal)
                for key, area in self.column_board.scrolls.items():
                    area.verticalScrollBar().setValue(positions.get(key, 0))
                return
            vertical = self.tracker_scroll.verticalScrollBar()
            vertical.setValue(min(vertical_position, vertical.maximum()))

        restore()
        QTimer.singleShot(0, self, restore)

    def _snapshot_for_question(
        self, question_id: str | None
    ) -> TrackerSnapshot | None:
        if question_id is None or self.module_snapshot is None:
            return None
        return next(
            (
                snapshot
                for snapshot in self.module_snapshot.question_sets
                if any(
                    column.question.id == question_id
                    for column in snapshot.columns
                )
            ),
            None,
        )

    def _set_marking_enabled(self, enabled: bool) -> None:
        for button in self.status_buttons.values():
            button.setEnabled(enabled)
        self.toolbar.setVisible(enabled)
        self.bookmark_button.setEnabled(enabled)
        self.note_button.setEnabled(enabled)
        self.open_marking_button.setEnabled(
            enabled and self.on_open_marking is not None
        )

    def _open_marking(self) -> None:
        if self.current_question_set_id is None or self.on_open_marking is None:
            return
        self.on_open_marking(
            self.current_question_set_id, self.selected_question_id
        )

    def show_sheet_browser(self) -> None:
        """Keep setup, navigation and drag/drop ordering available on demand."""
        if self.sheet_browser is None:
            self.sheet_browser = QDialog(self)
            self.sheet_browser.setWindowTitle("Browse and reorder sheets")
            self.sheet_browser.resize(460, 540)
            layout = dialog_layout(self.sheet_browser, "Browse sheets",
                "Double-click a sheet to open it. Drag within its category to reorder.")
            self.navigation_tree = ManagedLibraryTree()
            self.navigation_tree.reorder_requested.connect(self._reorder_sheet)
            self.navigation_tree.setObjectName("trackerNavigationTree")
            self.navigation_tree.setHeaderLabel("Modules and question sets")
            self.navigation_tree.currentItemChanged.connect(self._navigation_item_selected)
            self.navigation_tree.itemDoubleClicked.connect(
                lambda item, _: self.sheet_browser.accept()
                if item.data(0, self.QUESTION_SET_ID_ROLE) else None
            )
            layout.addWidget(self.navigation_tree)
            controls = QHBoxLayout()
            for text, callback in (("Expand all", self.navigation_tree.expandAll),
                                   ("Collapse all", self.navigation_tree.collapseAll),
                                   ("Done", self.sheet_browser.accept)):
                button = QPushButton(text)
                if text == "Done":
                    controls.addStretch()
                    primary(button)
                button.clicked.connect(callback)
                controls.addWidget(button)
            layout.addLayout(controls)
        self._populate_navigation(self.current_question_set_id)
        self.sheet_browser.open()

    def _reorder_sheet(self, question_set_id: str, position: int) -> None:
        self.library_service.reorder_question_set(question_set_id, position)
        self._populate_navigation(self.current_question_set_id)
        self.refresh_current()

    def _populate_navigation(self, selected_id: str | None = None) -> None:
        if self.navigation_tree is None:
            return
        records: dict[
            str,
            dict[
                str,
                dict[DocumentType, list[tuple[QuestionSet, ManagedFile]]],
            ],
        ] = defaultdict(
            lambda: defaultdict(lambda: defaultdict(list))
        )
        for managed_file in self.library_service.list_files():
            if managed_file.document_type is DocumentType.SOLUTION:
                continue
            parts = managed_file.relative_path.parts
            if len(parts) < 4:
                continue
            question_sets = self.library_service.question_sets_for_file(
                managed_file.id, FileRole.MAIN
            )
            for question_set in question_sets:
                records[parts[0]][parts[1]][managed_file.document_type].append(
                    (question_set, managed_file)
                )

        self.navigation_tree.blockSignals(True)
        self.navigation_tree.clear()
        selected_item: QTreeWidgetItem | None = None
        for year_name in sorted(records, key=str.casefold):
            year_item = QTreeWidgetItem([year_name])
            self.navigation_tree.addTopLevelItem(year_item)
            for module_name in sorted(records[year_name], key=str.casefold):
                module_item = QTreeWidgetItem([module_name])
                module_item.setData(0, self.YEAR_NAME_ROLE, year_name)
                module_item.setData(0, self.MODULE_NAME_ROLE, module_name)
                year_item.addChild(module_item)
                for document_type, category_name in (
                    (DocumentType.PROBLEM_SHEET, "Problem Sheets"),
                    (DocumentType.PAST_PAPER, "Past Papers"),
                ):
                    category_records = records[year_name][module_name].get(
                        document_type, []
                    )
                    if not category_records:
                        continue
                    category_item = QTreeWidgetItem([category_name])
                    category_item.setData(0, self.YEAR_NAME_ROLE, year_name)
                    category_item.setData(0, self.MODULE_NAME_ROLE, module_name)
                    module_item.addChild(category_item)
                    for question_set, managed_file in sorted(
                        category_records,
                        key=lambda pair: (
                            pair[0].display_order is None,
                            pair[0].display_order or 0,
                            pair[0].display_name.casefold(),
                            pair[0].id,
                        ),
                    ):
                        indicators: list[str] = []
                        if managed_file.availability is FileAvailability.MISSING:
                            indicators.append("Missing")
                        if question_set.setup_state is SetupState.NEEDS_SETUP:
                            indicators.append("Needs setup")
                        suffix = f" [{', '.join(indicators)}]" if indicators else ""
                        item = QTreeWidgetItem(
                            [f"{question_set.display_name}{suffix}"]
                        )
                        item.setData(
                            0, self.QUESTION_SET_ID_ROLE, question_set.id
                        )
                        item.setData(
                            0, self.SETUP_STATE_ROLE, question_set.setup_state.value
                        )
                        category_item.addChild(item)
                        if question_set.id == selected_id:
                            selected_item = item
        self.navigation_tree.expandAll()
        if selected_item is not None:
            self.navigation_tree.setCurrentItem(selected_item)
        self.navigation_tree.blockSignals(False)

    def _navigation_item_selected(
        self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None
    ) -> None:
        del previous
        if current is None:
            return
        question_set_id = current.data(0, self.QUESTION_SET_ID_ROLE)
        if question_set_id is None:
            ready_id = self._first_ready_question_set_id(current)
            if ready_id is not None:
                self.load_question_set(ready_id)
            return
        state = SetupState(current.data(0, self.SETUP_STATE_ROLE))
        if state is SetupState.NEEDS_SETUP:
            self._open_setup(str(question_set_id))
        else:
            self.load_question_set(str(question_set_id))

    def _first_ready_question_set_id(
        self, item: QTreeWidgetItem
    ) -> str | None:
        question_set_id = item.data(0, self.QUESTION_SET_ID_ROLE)
        setup_state = item.data(0, self.SETUP_STATE_ROLE)
        if (
            question_set_id is not None
            and setup_state == SetupState.READY.value
        ):
            return str(question_set_id)
        for index in range(item.childCount()):
            found = self._first_ready_question_set_id(item.child(index))
            if found is not None:
                return found
        return None

    def _open_setup(self, question_set_id: str) -> None:
        editor = QuestionEditorDialog(self.service, question_set_id, self, library_service=self.library_service)
        editor.exec()
        editor.deleteLater()
        self.undo_stack.clear()
        updated = self.service.get_question_set(question_set_id)
        if updated.setup_state is SetupState.READY:
            self._populate_navigation(question_set_id)
            self.load_question_set(question_set_id)
            return
        self._populate_navigation(self.current_question_set_id)
        if self.current_question_set_id is None:
            self.title_label.set_name("Setup not finished")
            self.title_label.setToolTip("")

    def _edit_questions(self) -> None:
        if self.current_question_set_id is None:
            return
        self._edit_question_set(self.current_question_set_id)

    def _edit_question_set(self, question_set_id: str) -> None:
        editor = QuestionEditorDialog(
            self.service, question_set_id, self, library_service=self.library_service
        )
        editor.exec()
        editor.deleteLater()
        self.undo_stack.clear()
        self._populate_navigation(self.current_question_set_id)
        self.refresh_current()

    def _attempt_requested(self, question_id: str, attempt_id: str) -> None:
        self.select_question(question_id)
        attempt = self.service.get_attempt(attempt_id)
        editor = AttemptEditorDialog(attempt, self)
        if editor.exec() != QDialog.DialogCode.Accepted:
            return
        if editor.delete_requested:
            self.undo_stack.push(DeleteAttemptCommand(self.service, attempt))
            return
        status = editor.selected_status()
        note = editor.note()
        if status != attempt.status or note != attempt.note:
            self.undo_stack.push(
                EditAttemptCommand(self.service, attempt, status, note)
            )

    def _open_question_attempts(self, question_id: str) -> None:
        self.select_question(question_id)
        column = next(
            (
                column
                for snapshot in (
                    self.module_snapshot.question_sets
                    if self.module_snapshot is not None
                    else ()
                )
                for column in snapshot.columns
                if column.question.id == question_id
            ),
            None,
        )
        if column is None:
            return
        editor = QuestionAttemptsDialog(
            self.service,
            self.undo_stack,
            question_id,
            column.visible_label,
            self,
        )
        self._attempt_history_open = True
        try:
            editor.exec()
        finally:
            self._attempt_history_open = False
            editor.deleteLater()
            if self._attempt_history_refresh_pending:
                self._attempt_history_refresh_pending = False
                # Return through the initiating cell's input event before
                # replacing the scroll content and destroying that cell.
                QTimer.singleShot(0, self, self.refresh_current)

    def _toggle_bookmark(self, question_id: str) -> None:
        toggle_default_bookmark(self.service, self.undo_stack, self.selection.ids, self)

    def _install_shortcuts(self) -> None:
        actions: dict[str, Callable[[], None]] = {
            "Left": lambda: self.navigate(-1),
            "Right": lambda: self.navigate(1),
            "Up": lambda: self.navigate_vertical(-1),
            "Down": lambda: self.navigate_vertical(1),
            "Ctrl+Z": self.undo_stack.undo,
            "Ctrl+Y": self.undo_stack.redo,
        }
        actions.update(
            {
                key: lambda status=status: self.mark_selected(status, advance=True)
                for key, status in STATUS_SHORTCUTS.items()
            }
        )
        for key, action in actions.items():
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(
                lambda selected_action=action: self._route_shortcut(
                    selected_action
                )
            )
            self._shortcuts.append(shortcut)

    def _route_shortcut(self, action: Callable[[], None]) -> None:
        if text_entry_has_focus():
            return
        action()

    def _undo_stack_changed(self, index: int) -> None:
        del index
        if self._attempt_history_open:
            self._attempt_history_refresh_pending = True
            return
        self.refresh_current()


def text_entry_has_focus() -> bool:
    widget = QApplication.focusWidget()
    while widget is not None:
        if isinstance(
            widget,
            (QLineEdit, QPlainTextEdit, QTextEdit, QAbstractSpinBox),
        ):
            return True
        if isinstance(widget, QComboBox) and widget.isEditable():
            return True
        widget = widget.parentWidget()
    return False


def _contiguous_runs(indexes: list[int]) -> tuple[tuple[int, int], ...]:
    if not indexes:
        return ()
    runs: list[tuple[int, int]] = []
    start = previous = indexes[0]
    for index in indexes[1:]:
        if index != previous + 1:
            runs.append((start, previous))
            start = index
        previous = index
    runs.append((start, previous))
    return tuple(runs)
