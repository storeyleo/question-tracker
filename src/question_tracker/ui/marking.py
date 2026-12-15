from __future__ import annotations

from collections.abc import Callable

from shiboken6 import isValid
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QUndoStack
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from question_tracker.application.library_service import LibraryError, LibraryService
from question_tracker.application.tracker_appearance import load_tracker_appearance
from question_tracker.application.tracker_view import (
    TrackerSnapshot,
    adjacent_leaf_id,
    build_tracker_snapshot,
)
from question_tracker.application.tracking_service import TrackingService
from question_tracker.domain.library import FileAvailability, FileRole, LibraryModule
from question_tracker.domain.tracking import AttemptStatus, SetupState
from question_tracker.ui.reference_dialog import ReferenceDialog
from question_tracker.ui.bookmark_controls import (
    BookmarkButton,
    install_bookmark_menu,
    toggle_default_bookmark,
)
from question_tracker.ui.layout_spacing import CONTROL_SPACING, compact_layout
from question_tracker.ui.pdf_pane import PdfPane
from question_tracker.ui.notes import QuestionNote
from question_tracker.ui.tracker import (
    ATTEMPT_STYLES,
    STATUS_SHORTCUTS,
    TrackerMetrics,
    AttemptEditorDialog,
    HierarchyHeadingLabel,
    add_label_bands,
    QuestionAttemptsDialog,
    QuestionCell,
    text_entry_has_focus,
)
from question_tracker.ui.selection import QuestionSelection, label_button
from question_tracker.ui.tracker_commands import (
    push_group,
    AddAttemptCommand,
    DeleteAttemptCommand,
    EditAttemptCommand,
)


COMPACT_TRACKER_SCALE = 0.6


def _compact_scaled(value: int) -> int:
    return max(1, round(value * COMPACT_TRACKER_SCALE))


class CompactQuestionStrip(QWidget):
    """A single horizontally scrollable row of tracker questions."""

    question_selected = Signal(str)
    attempt_requested = Signal(str, str)
    details_requested = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.question_cells: dict[str, QuestionCell] = {}
        self._selected_id: str | None = None
        self._scroll = QScrollArea()
        self._scroll.setObjectName("compactTrackerScroll")
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._scroll)

    def render(
        self, snapshot: TrackerSnapshot | None, selected_question_id: str | None
    ) -> None:
        # A history edit can rebuild the strip while Qt is still dispatching
        # a click to the old question. Retire its widgets after that event.
        previous = self._scroll.horizontalScrollBar().value()
        old = self._scroll.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
        self.question_cells = {}
        self._selected_id = selected_question_id
        if snapshot is None or not snapshot.columns:
            self.hide()
            return

        content = QWidget()
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        metrics = TrackerMetrics(load_tracker_appearance())
        grid.setHorizontalSpacing(round(metrics.horizontal_spacing * COMPACT_TRACKER_SCALE))
        grid.setVerticalSpacing(_compact_scaled(metrics.vertical_spacing))

        row = add_label_bands(grid, 0, snapshot, range(len(snapshot.columns)),
                              COMPACT_TRACKER_SCALE, metrics.appearance, "compactTopicSpan")
        depth = 2 if any(column.depth for column in snapshot.columns) else 1
        for index, column in enumerate(snapshot.columns):
            cell = QuestionCell(column, COMPACT_TRACKER_SCALE, appearance=metrics.appearance, refined=True)
            cell.selected.connect(self.question_selected)
            cell.attempt_requested.connect(self.attempt_requested)
            cell.details_requested.connect(self.details_requested)
            cell.set_selected(column.question.id == selected_question_id)
            grid.addWidget(cell, row + depth, index)
            self.question_cells[column.question.id] = cell

        for heading in snapshot.hierarchy_headings:
            label = HierarchyHeadingLabel(
                heading.question.local_label, metrics.appearance, COMPACT_TRACKER_SCALE, level=heading.depth
            )
            label.setObjectName(f"compactHierarchyHeading-{heading.question.id}")
            label.setToolTip(heading.visible_label)
            first, last = heading.start_column, heading.end_column
            label.set_leaf_span(
                self.question_cells[snapshot.columns[first].question.id],
                self.question_cells[snapshot.columns[last].question.id],
            )
            grid.addWidget(label, row + heading.depth, first, 1, last - first + 1)

        self._scroll.setWidget(content)
        self.show()
        self._fit_strip()
        bar = self._scroll.horizontalScrollBar()
        bar.setValue(min(previous, bar.maximum()))
        self.reveal(selected_question_id)

    def reveal(self, question_id: str | None) -> None:
        self._selected_id = question_id
        if question_id in self.question_cells:
            self._scroll.ensureWidgetVisible(self.question_cells[question_id], 12, 0)

    def _fit_strip(self) -> None:
        content = self._scroll.widget()
        if content is None:
            return
        size = content.minimumSizeHint()
        extra = self._scroll.horizontalScrollBar().sizeHint().height() if size.width() > self.width() else 0
        self._scroll.setFixedHeight(size.height() + extra)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_strip()
        self.reveal(self._selected_id)


class CompactTrackerWidget(QWidget):
    """Single-question-set marking controls backed by existing services and undo."""

    def __init__(
        self,
        service: TrackingService,
        library_service: LibraryService,
        undo_stack: QUndoStack,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.library_service = library_service
        self.undo_stack = undo_stack
        self.active_question_set_id: str | None = None
        self.selection = QuestionSelection()
        self.selected_question_id: str | None = None
        self.snapshot: TrackerSnapshot | None = None
        self.status_buttons: dict[AttemptStatus, QPushButton] = {}
        self._shortcuts: list[QShortcut] = []
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumWidth(0)
        self.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )

        self.active_selector = QComboBox()
        self.active_selector.setObjectName("activeMarkingQuestionSet")
        self.active_selector.currentIndexChanged.connect(
            self._active_selector_changed
        )
        self.position_label = QLabel("No active tracker")
        self.position_label.setObjectName("compactQuestionPosition")
        self.progress_label = QLabel("")
        self.progress_label.setObjectName("compactProgress")
        self.undo_button = QPushButton("Undo")
        self.undo_button.setObjectName("markingUndoButton")
        self.undo_button.clicked.connect(undo_stack.undo)
        self.redo_button = QPushButton("Redo")
        self.redo_button.setObjectName("markingRedoButton")
        self.redo_button.clicked.connect(undo_stack.redo)
        undo_stack.canUndoChanged.connect(self.undo_button.setEnabled)
        undo_stack.canRedoChanged.connect(self.redo_button.setEnabled)
        undo_stack.indexChanged.connect(self._undo_stack_changed)

        self.active_selector.setAccessibleName("Active question set")
        self.active_selector.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.active_selector.setMinimumWidth(94)
        self.position_label.setTextFormat(Qt.TextFormat.PlainText)
        self.position_label.setMaximumWidth(90)
        self.position_label.setStyleSheet("font-weight: 600;")
        self.progress_label.setStyleSheet("color: palette(placeholder-text);")
        # Edit menu and keyboard shortcuts own undo and redo in the main window.
        for button in (self.undo_button, self.redo_button):
            button.setParent(self)
            button.hide()

        header = QHBoxLayout()
        header.setSpacing(6)
        self.header = header
        context = QHBoxLayout()
        context.addWidget(self.active_selector, 1)
        context.addWidget(self.progress_label)
        context.addWidget(self.position_label)
        header.addLayout(context, 1)
        actions = QHBoxLayout()
        header.addLayout(actions)
        for shortcut, status in STATUS_SHORTCUTS.items():
            style = ATTEMPT_STYLES[status]
            button = QPushButton(shortcut)
            button.setObjectName(f"compactMark{status.value.title().replace('_', '')}Button")
            button.setAccessibleName(style.label)
            button.setToolTip(f"{style.label} ({shortcut})")
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFixedSize(26, 26)
            button.setStyleSheet(
                f"QPushButton {{ background: {style.colour}; color: {style.text_colour}; "
                "font-weight: 600; padding: 0; border: 1px solid transparent; border-radius: 4px; }"
                "QPushButton:hover, QPushButton:focus { border-color: palette(window-text); }"
            )
            button.clicked.connect(
                lambda checked=False, selected_status=status: self.mark_selected(
                    selected_status, advance=True
                )
            )
            actions.addWidget(button)
            self.status_buttons[status] = button
        self.bookmark_button = BookmarkButton()
        self.bookmark_button.setObjectName("compactBookmarkButton")
        self.bookmark_button.clicked.connect(self._toggle_bookmark)
        self.label_button = label_button(self)
        self.note_button = QPushButton("Note")
        self.note_button.setObjectName("compactNoteButton")
        self.question_note = QuestionNote(
            self, lambda: self.strip.question_cells, lambda: self.strip.reveal(self.selected_question_id)
        )
        self.note_button.clicked.connect(self.question_note.edit)
        self.history_button = QPushButton("History")
        self.history_button.setObjectName("compactHistoryButton")
        self.history_button.setToolTip("View, edit or delete attempts for the selected question")
        self.history_button.clicked.connect(
            lambda: self._open_question_attempts(self.selected_question_id)
            if self.selected_question_id is not None else None
        )
        actions.addWidget(self.bookmark_button)
        actions.addWidget(self.label_button)
        actions.addWidget(self.note_button)
        actions.addWidget(self.history_button)

        self.strip = CompactQuestionStrip()
        self.strip.setObjectName("compactQuestionStrip")
        self.strip.hide()
        self.strip.question_selected.connect(lambda key: self.select_question(
            key, modifiers=QApplication.keyboardModifiers()))
        self.strip.attempt_requested.connect(self._attempt_requested)
        self.strip.details_requested.connect(self._open_question_attempts)

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        compact_layout(layout, margin=CONTROL_SPACING)
        layout.addLayout(header)
        layout.addWidget(self.strip)
        self._history_open = False

        self._populate_active_selector()
        install_bookmark_menu(self.bookmark_button, service, undo_stack,
                              lambda: self.selection.ids, self.refresh)
        self._set_tracking_enabled(False)

    def install_shortcuts(
        self,
        parent: QWidget,
        *,
        previous_pdf_page: Callable[[], None] | None = None,
        next_pdf_page: Callable[[], None] | None = None,
    ) -> None:
        self.question_note.setParent(parent)
        actions: dict[str, Callable[[], None]] = {
            "Left": lambda: self.navigate(-1),
            "Right": lambda: self.navigate(1),
            "Ctrl+Z": self.undo_stack.undo,
            "Ctrl+Y": self.undo_stack.redo,
        }
        if previous_pdf_page is not None:
            actions["Up"] = previous_pdf_page
        if next_pdf_page is not None:
            actions["Down"] = next_pdf_page
        actions.update(
            {
                key: lambda status=status: self.mark_selected(status, advance=True)
                for key, status in STATUS_SHORTCUTS.items()
            }
        )
        for key, action in actions.items():
            shortcut = QShortcut(QKeySequence(key), parent)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(
                lambda selected_action=action: self._route_shortcut(selected_action)
            )
            self._shortcuts.append(shortcut)

    def set_active_question_set(
        self, question_set_id: str | None, selected_question_id: str | None = None
    ) -> None:
        if question_set_id is None:
            self.active_selector.setCurrentIndex(0)
            return
        index = self.active_selector.findData(question_set_id)
        if index < 0:
            return
        self.active_selector.blockSignals(True)
        self.active_selector.setCurrentIndex(index)
        self.active_selector.blockSignals(False)
        self.active_question_set_id = question_set_id
        self.selected_question_id = selected_question_id
        self.refresh()

    def refresh(self) -> None:
        self.active_selector.setToolTip(self.active_selector.currentText())
        if self.active_question_set_id is None:
            self.snapshot = None
            self.selected_question_id = None
            self.position_label.setText("No active tracker")
            self.progress_label.setText("")
            self.selection.clear()
            self.strip.render(None, None)
            self._set_tracking_enabled(False)
            return
        self.snapshot = build_tracker_snapshot(
            self.service, self.active_question_set_id
        )
        question_ids = [
            column.question.id for column in self.snapshot.columns
        ]
        if self.selected_question_id not in question_ids:
            self.selected_question_id = question_ids[0] if question_ids else None
        self.strip.render(self.snapshot, self.selected_question_id)
        if self.selected_question_id:
            self.selection.choose(self.selected_question_id, self.snapshot,
                                  self.strip.question_cells, restore=True)
        else:
            self.selection.clear()
        self._update_selected_state()
        progress = self.snapshot.progress
        if progress.mastered:
            progress_text = "Mastered"
        elif progress.complete:
            progress_text = "Complete"
        else:
            progress_text = f"{self.snapshot.attempted_count} / {len(self.snapshot.columns)}"
        self.progress_label.setText(progress_text)
        self.progress_label.setToolTip(f"{self.snapshot.attempted_count} of {len(self.snapshot.columns)} attempted")
        self._set_tracking_enabled(self.selected_question_id is not None)

    def select_question(self, question_id: str, *, modifiers=Qt.KeyboardModifier.NoModifier) -> None:
        if self.snapshot is None or question_id not in self.strip.question_cells:
            return
        self.question_note.finish()
        question_id = self.selection.choose(question_id, self.snapshot, self.strip.question_cells, modifiers)
        self.selected_question_id = question_id
        self.strip.reveal(question_id)
        self._update_selected_state()
        self.setFocus(Qt.FocusReason.OtherFocusReason)

    def navigate(self, offset: int) -> None:
        if self.snapshot is None:
            return
        target = adjacent_leaf_id(self.snapshot, self.selected_question_id, offset)
        if target is not None:
            self.select_question(target)

    def mark_selected(
        self, status: AttemptStatus, *, advance: bool = False
    ) -> None:
        if self.selected_question_id is None:
            return
        ids = self.selection.ids
        push_group(self.undo_stack, f"Mark {len(ids)} questions", [
            AddAttemptCommand(self.service, key, status) for key in ids
        ])
        if advance and len(ids) == 1:
            self.navigate(1)

    def _populate_active_selector(self) -> None:
        selected_id = self.active_question_set_id
        self.active_selector.blockSignals(True)
        self.active_selector.clear()
        self.active_selector.addItem("Select a ready question set…", None)
        for question_set in self.service.list_question_sets(SetupState.READY):
            module = self.library_service.module_for_question_set(question_set.id)
            label = (
                f"{module.module_name} — {question_set.display_name}"
                if module is not None
                else question_set.display_name
            )
            self.active_selector.addItem(label, question_set.id)
        index = self.active_selector.findData(selected_id)
        self.active_selector.setCurrentIndex(max(0, index))
        self.active_selector.blockSignals(False)

    def _active_selector_changed(self, index: int) -> None:
        question_set_id = self.active_selector.itemData(index)
        self.active_question_set_id = (
            str(question_set_id) if question_set_id is not None else None
        )
        self.selected_question_id = None
        self.refresh()

    def _update_selected_state(self) -> None:
        if self.snapshot is None or self.selected_question_id is None:
            self.position_label.setText("No selected question")
            self.bookmark_button.refresh_state()
            self.note_button.setText("Note")
            return
        columns = list(self.snapshot.columns)
        index = next(
            index
            for index, column in enumerate(columns)
            if column.question.id == self.selected_question_id
        )
        column = columns[index]
        self.position_label.setText(self.selection.caption(column.visible_label))
        self.history_button.setEnabled(len(self.selection.ids) == 1)
        self.position_label.setToolTip(f"Question {index + 1} of {len(columns)} · {column.visible_label}")
        self.bookmark_button.refresh_state()
        self.note_button.setText("Note ●" if column.question.note else "Note")
        self.question_note.select(column.question)

    def _set_tracking_enabled(self, enabled: bool) -> None:
        for button in (*self.status_buttons.values(), self.bookmark_button, self.label_button, self.note_button, self.history_button):
            button.setEnabled(enabled)
            button.setVisible(enabled)
        self.history_button.setEnabled(enabled and len(self.selection.ids) == 1)
        self._fit_header()
        self.undo_button.setEnabled(self.undo_stack.canUndo())
        self.redo_button.setEnabled(self.undo_stack.canRedo())

    def _fit_header(self) -> None:
        selected = self.selected_question_id is not None
        actions = sum(b.sizeHint().width() for b in (self.label_button, self.note_button, self.history_button))
        narrow = self.width() < 450 + actions
        self.header.setDirection(
            QHBoxLayout.Direction.TopToBottom if narrow else QHBoxLayout.Direction.LeftToRight
        )
        self.bookmark_button.set_compact(
            self.isVisible() and self.width() < actions + self.bookmark_button.fontMetrics().horizontalAdvance("★ Other bookmarks") + 193
        )
        self.progress_label.setVisible(selected and (narrow or self.width() >= 660))
        self.position_label.setVisible(selected)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_header()

    def _toggle_bookmark(self) -> None:
        if self.selected_question_id is None:
            return
        toggle_default_bookmark(self.service, self.undo_stack, self.selection.ids, self)

    def keyPressEvent(self, event):
        if text_entry_has_focus() or not self.question_note.start_typing(event):
            super().keyPressEvent(event)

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
        if self.snapshot is None:
            return
        column = next(
            column
            for column in self.snapshot.columns
            if column.question.id == question_id
        )
        editor = QuestionAttemptsDialog(
            self.service,
            self.undo_stack,
            question_id,
            column.visible_label,
            self,
        )
        self._history_open = True
        try:
            editor.exec()
        finally:
            self._history_open = False
            editor.deleteLater()
            # Wait for a double-click on the originating cell to return.
            QTimer.singleShot(0, self, self.refresh)

    def _route_shortcut(self, action: Callable[[], None]) -> None:
        if text_entry_has_focus():
            return
        action()

    def _undo_stack_changed(self, index: int) -> None:
        del index
        # An externally owned QUndoStack also emits indexChanged when its
        # destructor clears it. Its C++ methods are unavailable by then.
        if not self._history_open and isValid(self.undo_stack):
            self.refresh()


class MarkingWorkspace(QWidget):
    """Single PDF viewer with an optional comparison and a shared tracker."""

    def __init__(
        self,
        service: TrackingService,
        library_service: LibraryService,
        undo_stack: QUndoStack,
        *,
        on_back: Callable[[], None] | None = None,
        initial_question_set_id: str | None = None,
        initial_question_id: str | None = None,
        initial_file_id: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.library_service = library_service
        self.undo_stack = undo_stack
        self.on_back = on_back
        self.setMinimumWidth(0)
        self.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )
        try:
            library_service.refresh()
        except LibraryError as error:
            QMessageBox.warning(self, "Refresh Library", str(error))

        self.back_button = QPushButton("Back to Home")
        self.back_button.setObjectName("markingBackButton")
        self.back_button.setVisible(on_back is not None)
        if on_back is not None:
            self.back_button.clicked.connect(on_back)

        self.tracker_toggle_button = QToolButton()
        self.tracker_toggle_button.setObjectName("toggleCompactTrackerButton")
        self.tracker_toggle_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.tracker_toggle_button.setAutoRaise(True)
        self.tracker_toggle_button.setCheckable(True)
        self.tracker_toggle_button.setChecked(True)
        self.side_by_side_button = QCheckBox("Side by side")
        self.side_by_side_button.setObjectName("sideBySideButton")
        self.side_by_side_button.setToolTip("Compare two PDFs and drag the divider to resize them")
        self.sync_button = QCheckBox("Sync scrolling")
        self.sync_button.setObjectName("syncPdfScrolling")
        self.sync_button.setToolTip("Link vertical scroll positions by percentage through each document")
        self.sync_button.hide()
        self._syncing = False
        self._split_sizes = [600, 600]
        self._pending_reference: str | None = None

        # Keep the controls in reach even when the tracker is collapsed.
        bar = QFrame()
        bar.setObjectName("markingWorkspaceControls")
        bar.setStyleSheet("""
            QFrame#markingWorkspaceControls {
                border: none; border-top: 1px solid palette(mid); background: palette(button);
            }
            #toggleCompactTrackerButton { padding: 3px 6px; border: none; border-radius: 4px; }
            #toggleCompactTrackerButton:hover { background: palette(highlight); }
        """)
        controls = QHBoxLayout(bar)
        self.workspace_controls = controls
        controls.setContentsMargins(8, 3, 14, 3)
        controls.setSpacing(16)
        left = QHBoxLayout()
        left.addWidget(self.tracker_toggle_button)
        left.addWidget(self.back_button)
        left.addStretch()
        right = QHBoxLayout()
        right.addWidget(self.sync_button)
        right.addWidget(self.side_by_side_button)
        controls.addLayout(left, 1)
        controls.addLayout(right)

        self.left_pane = PdfPane(library_service, "left")
        self.right_pane = PdfPane(library_service, "right")
        self.document_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.document_splitter.setObjectName("markingDocumentSplitter")
        self.document_splitter.addWidget(self.left_pane)
        self.document_splitter.addWidget(self.right_pane)
        self.document_splitter.setChildrenCollapsible(False)
        self.document_splitter.setHandleWidth(6)
        self.document_splitter.setStyleSheet(
            "QSplitter::handle { background: palette(mid); }"
            "QSplitter::handle:hover { background: palette(placeholder-text); }"
        )
        self.document_splitter.setMinimumWidth(0)
        self.document_splitter.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )
        self.right_pane.hide()
        self.right_pane.set_comparison_mode(True)
        self.active_pdf_pane = self.left_pane
        self._set_active_pdf_pane(self.left_pane)
        for pane in (self.left_pane, self.right_pane):
            pane.interaction_occurred.connect(lambda p=pane: self._set_active_pdf_pane(p))
            pane.pdf_view.verticalScrollBar().valueChanged.connect(
                lambda value, p=pane: self._sync_scroll(p)
            )
            pane.document.statusChanged.connect(self._update_sync_control)
            pane.mode_changed.connect(self._update_sync_control)
        self.left_pane.mode_changed.connect(self._primary_changed)
        self.side_by_side_button.toggled.connect(self._set_side_by_side)
        self.sync_button.toggled.connect(self._sync_toggled)
        self.find_shortcut = QShortcut(QKeySequence("Ctrl+F"), self)
        self.find_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.find_shortcut.activated.connect(lambda: self.active_pdf_pane.show_find())

        self.compact_tracker = CompactTrackerWidget(
            service, library_service, undo_stack
        )
        self.compact_tracker.setObjectName("markingCompactTracker")
        self.compact_tracker.active_selector.currentIndexChanged.connect(self._sheet_changed)
        self.no_solution = QWidget()
        empty = QVBoxLayout(self.no_solution)
        empty.addStretch()
        empty.addWidget(QLabel("No solution linked"), 0, Qt.AlignmentFlag.AlignCenter)
        self.link_solution_button = QPushButton("Link solution…")
        self.link_solution_button.clicked.connect(self._link_solution)
        empty.addWidget(self.link_solution_button, 0, Qt.AlignmentFlag.AlignCenter)
        browse = QPushButton("Browse files")
        browse.clicked.connect(self.right_pane.show_files)
        empty.addWidget(browse, 0, Qt.AlignmentFlag.AlignCenter)
        empty.addStretch()
        self.right_pane.mode_stack.addWidget(self.no_solution)
        self.compact_tracker.install_shortcuts(
            self,
            previous_pdf_page=lambda: self._navigate_active_pdf(-1),
            next_pdf_page=lambda: self._navigate_active_pdf(1),
        )
        self.tracker_toggle_button.toggled.connect(
            self._tracker_visibility_changed
        )

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.document_splitter, 1)
        layout.addWidget(bar)
        layout.addWidget(self.compact_tracker)
        self._tracker_visibility_changed(True)

        if initial_question_set_id is not None:
            self._load_question_set_context(
                initial_question_set_id, initial_question_id
            )
        elif initial_file_id is not None:
            self._load_file_context(initial_file_id)

    @property
    def active_question_set_id(self) -> str | None:
        """Current tracking context exposed to the application navigator."""
        return self.compact_tracker.active_question_set_id

    @property
    def selected_question_id(self) -> str | None:
        return self.compact_tracker.selected_question_id

    def _load_question_set_context(
        self, question_set_id: str, selected_question_id: str | None
    ) -> None:
        question_set = self.service.get_question_set(question_set_id)
        if question_set.setup_state is SetupState.READY:
            self.compact_tracker.set_active_question_set(
                question_set_id, selected_question_id
            )
        self._open_sheet_pdf(question_set_id)

    def _open_sheet_pdf(self, question_set_id):
        module = self.library_service.module_for_question_set(question_set_id)
        main_files = self.library_service.files_for_question_set(
            question_set_id, FileRole.MAIN
        )
        self.left_pane.refresh_browser(
            focus_module=module,
            highlighted_file_ids=(file.id for file in main_files),
        )
        if len(main_files) == 1:
            self.left_pane.open_managed_file(main_files[0].id)

    def keyPressEvent(self, event):
        if text_entry_has_focus() or not self.compact_tracker.question_note.start_typing(event):
            super().keyPressEvent(event)

    def _sheet_changed(self):
        sheet_id = self.active_question_set_id
        if not sheet_id:
            return
        self._pending_reference = None
        self.right_pane.show_files()
        self.left_pane.show_files()
        self._open_sheet_pdf(sheet_id)
        self._set_active_pdf_pane(self.left_pane)
        if self.side_by_side:
            self._choose_reference(prefer_first=True)

    def _link_solution(self):
        ReferenceDialog(self.library_service, self._solution_sheet, self).exec()
        self.refresh_links()

    def refresh_links(self):
        if self.side_by_side and self.right_pane.current_file_id is None:
            self._choose_reference()

    def _load_file_context(self, file_id: str) -> None:
        managed_file = self.library_service.get_file(file_id)
        parts = managed_file.relative_path.parts
        module = (
            LibraryModule(parts[0], parts[1]) if len(parts) >= 2 else None
        )
        self.left_pane.refresh_browser(
            focus_module=module, highlighted_file_ids=(file_id,)
        )
        self.left_pane.open_managed_file(file_id)

    @property
    def side_by_side(self) -> bool:
        return self.side_by_side_button.isChecked()

    @property
    def document_ids(self) -> tuple[str | None, str | None]:
        return self.left_pane.current_file_id, self.right_pane.current_file_id or self._pending_reference

    def restore_documents(self, documents, *, side_by_side: bool = False) -> None:
        """Resume the primary PDF now, deferring the second until it is visible."""
        available = {f.id for f in self.library_service.list_files() if f.availability is FileAvailability.PRESENT}
        left, right = (file_id if file_id in available else None for file_id in documents)
        # Older versions opened standalone solutions in the right pane.
        if not left and right and not side_by_side and self.left_pane.current_file_id is None:
            left, right = right, None
        if left and left != self.left_pane.current_file_id:
            self.left_pane.open_managed_file(left)
        self._pending_reference = right
        self.side_by_side_button.setChecked(side_by_side)

    def _primary_changed(self, mode: str) -> None:
        # A different primary PDF opened in single view should not inherit
        # a hidden comparison from the previous sheet. Leave visible panes
        # independent while the user is comparing documents.
        if not self.side_by_side:
            self._pending_reference = None
            if self.right_pane.current_file_id is not None:
                self.right_pane.show_files()

    def _choose_reference(self, *, prefer_first=False) -> None:
        if self.right_pane.current_file_id is not None:
            return
        if self._pending_reference:
            self.right_pane.open_managed_file(self._pending_reference)
            self._pending_reference = None
            return
        self.right_pane.show_files()
        file_id = self.left_pane.current_file_id
        sets = self.library_service.question_sets_for_file(file_id, FileRole.MAIN) if file_id else ()
        if len(sets) != 1:
            self.right_pane.refresh_browser(highlighted_file_ids=())
            return
        sheet_id = sets[0].id
        references = self.library_service.files_for_question_set(sheet_id, FileRole.REFERENCE)
        self.right_pane.refresh_browser(
            focus_module=self.library_service.module_for_question_set(sheet_id),
            highlighted_file_ids=(file.id for file in references),
        )
        if not references:
            self._solution_sheet = sheet_id
            self.right_pane.mode_stack.setCurrentWidget(self.no_solution)
        elif len(references) == 1 or prefer_first:
            self.right_pane.open_managed_file(references[0].id)

    def _set_side_by_side(self, enabled: bool) -> None:
        if enabled:
            self.right_pane.show()
            self.document_splitter.setSizes(self._split_sizes)
            self._choose_reference()
        else:
            sizes = self.document_splitter.sizes()
            if all(sizes):
                self._split_sizes = sizes
            self.right_pane.hide()
            self._set_active_pdf_pane(self.left_pane)
        self.left_pane.set_comparison_mode(enabled)
        self.sync_button.setVisible(enabled)
        self._update_sync_control()

    def _update_sync_control(self, *_args) -> None:
        ready = self.side_by_side and all(
            pane.mode == "pdf" and pane.document.status() == QPdfDocument.Status.Ready
            for pane in (self.left_pane, self.right_pane)
        )
        self.sync_button.setEnabled(ready)
        if not ready:
            self.sync_button.setChecked(False)

    def _sync_toggled(self, enabled: bool) -> None:
        if enabled:
            self._sync_scroll(self.active_pdf_pane)

    def _sync_scroll(self, source: PdfPane) -> None:
        if self._syncing or not self.sync_button.isChecked() or not self.side_by_side:
            return
        target = self.right_pane if source is self.left_pane else self.left_pane
        origin = source.pdf_view.verticalScrollBar()
        destination = target.pdf_view.verticalScrollBar()
        if not origin.maximum() or not destination.maximum():
            return
        # Keep page navigation signals intact on the destination, but do
        # not echo its rounded position back into the source scrollbar.
        self._syncing = True
        try:
            destination.setValue(round(origin.value() * destination.maximum() / origin.maximum()))
        finally:
            self._syncing = False

    def _set_active_pdf_pane(self, pane: PdfPane) -> None:
        if pane is self.right_pane and not self.side_by_side:
            return
        self.active_pdf_pane = pane
        self.left_pane.set_active(pane is self.left_pane)
        self.right_pane.set_active(pane is self.right_pane)

    def _navigate_active_pdf(self, offset: int) -> None:
        if self.active_pdf_pane.mode != "pdf":
            return
        if offset < 0:
            self.active_pdf_pane.previous_page()
        elif offset > 0:
            self.active_pdf_pane.next_page()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        needed = (self.tracker_toggle_button.sizeHint().width() + self.side_by_side_button.sizeHint().width()
                  + self.sync_button.sizeHint().width() + 72)
        if not self.back_button.isHidden():
            needed += self.back_button.sizeHint().width()
        wrap = self.width() < needed
        self.workspace_controls.setSpacing(3 if wrap else 16)
        self.workspace_controls.setDirection(
            QHBoxLayout.Direction.TopToBottom if wrap else QHBoxLayout.Direction.LeftToRight
        )

    def _tracker_visibility_changed(self, visible: bool) -> None:
        self.compact_tracker.setVisible(visible)
        self.tracker_toggle_button.setArrowType(Qt.ArrowType.DownArrow if visible else Qt.ArrowType.UpArrow)
        self.tracker_toggle_button.setText(
            "Hide tracker" if visible else "Show tracker"
        )
