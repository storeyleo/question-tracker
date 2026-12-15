from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, QTimer, Qt
from PySide6.QtGui import QAction, QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QDialog,
    QGridLayout,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from question_tracker.application.library_service import LibraryService
from question_tracker.application.tracking_service import (
    TrackingError,
    TrackingService,
    ValidationError,
)
from question_tracker.domain.library import FileRole
from question_tracker.domain.questions import (
    Question,
    QuestionStructureError,
    question_depth,
    visible_question_label,
)
from question_tracker.domain.tracking import NoteConflictPolicy, SetupState, Topic
from question_tracker.ui.colours import contrasting_text_colour
from question_tracker.ui.dialogs import dialog_layout, divider, form_layout, heading, hint, primary, swatch
from question_tracker.ui.pdf_pane import PdfPane
from question_tracker.ui.question_grid import QuestionGrid
from question_tracker.ui.counter_dialog import CounterDialog
from question_tracker.ui.quick_builder import QuickBuilderDialog


class QuestionEditorDialog(QDialog):
    """Service-backed editor for question-set setup and structural changes."""

    def __init__(
        self,
        service: TrackingService,
        question_set_id: str,
        parent: QWidget | None = None,
        *,
        library_service: LibraryService | None = None,
    ) -> None:
        super().__init__(parent)
        self.service = service
        self.question_set_id = question_set_id
        self._questions: tuple[Question, ...] = ()
        self._topics: tuple[Topic, ...] = ()
        self._question_items: dict[str, QTreeWidgetItem] = {}
        self._loading_question_details = False

        question_set = service.get_question_set(question_set_id)
        self.setWindowTitle(f"Question setup — {question_set.display_name}")
        self.resize(1000, 700)

        self.display_name_edit = QLineEdit(question_set.display_name)
        self.display_name_edit.setObjectName("displayNameEdit")
        self.display_name_edit.editingFinished.connect(self._save_display_name)
        self.general_note_edit = QPlainTextEdit(question_set.general_note)
        self.general_note_edit.setObjectName("generalNoteEdit")
        self.general_note_edit.textChanged.connect(self._save_general_note)
        self.general_note_edit.setPlaceholderText("Notes for the whole question set")
        self.general_note_edit.setFixedHeight(54)
        metadata = form_layout()
        metadata.addRow("Display name", self.display_name_edit)
        metadata.addRow("General note", self.general_note_edit)

        self.question_tree = QTreeWidget()
        self.question_tree.setObjectName("questionTree")
        self.question_tree.setColumnCount(2)
        self.question_tree.setHeaderLabels(("Question hierarchy", "Labels"))
        self.question_tree.setAccessibleName("Question hierarchy")
        self.question_tree.header().setStretchLastSection(False)
        self.question_tree.header().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.question_tree.setIndentation(18)
        self.question_tree.setSelectionMode(
            QAbstractItemView.SelectionMode.ExtendedSelection
        )
        self.question_tree.itemSelectionChanged.connect(
            self._question_selection_changed
        )

        question_buttons = QGridLayout()
        self.manual_button = QPushButton("Manual")
        self.manual_button.setAutoDefault(False)
        manual = QMenu(self.manual_button)
        self.manual_button.setMenu(manual)
        self.add_root_action = manual.addAction("Add root…", self._add_root)
        self.add_sibling_action = manual.addAction("Add sibling…", self._add_sibling)
        self.add_child_action = manual.addAction("Add child…", self._add_child)
        self.rename_button = self._button("Rename", "renameQuestionButton", self._rename)
        self.move_up_button = self._button("Move up", "moveQuestionUpButton", self._move_up)
        self.move_down_button = self._button(
            "Move down", "moveQuestionDownButton", self._move_down
        )
        self.reparent_button = self._button(
            "Change parent", "reparentQuestionButton", self._reparent
        )
        self.delete_button = self._button("Delete", "deleteQuestionButton", self._delete)
        for index, button in enumerate(
            (
                self.manual_button,
                self.rename_button,
                self.move_up_button,
                self.move_down_button,
                self.reparent_button,
                self.delete_button,
            )
        ):
            question_buttons.addWidget(button, index // 3, index % 3)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 12, 0)
        self.quick_builder_button = self._button(
            "Quick builder…", "quickBuilderButton", self._quick_build
        )
        structure_tools = QHBoxLayout()
        self.grid_button = QPushButton("Add questions")
        self.grid_button.setAutoDefault(False)
        self.grid_button.setCheckable(True)
        self.grid_button.setChecked(True)
        structure_tools.addWidget(self.grid_button)
        structure_tools.addStretch()
        self.counters_button = self._button("Counters\u2026", "questionCountersButton", self._edit_counters)
        structure_tools.addWidget(self.counters_button)
        structure_tools.addWidget(self.quick_builder_button)
        left_layout.addLayout(structure_tools)
        self.question_grid = QuestionGrid()
        self.grid_hint = hint(QuestionGrid.guidance)
        self.question_grid.status.connect(self.grid_hint.setText)
        self.question_grid.requested.connect(self._add_grid_questions)
        self.grid_button.toggled.connect(self.question_grid.setVisible)
        self.grid_button.toggled.connect(self.grid_hint.setVisible)
        self.grid_button.toggled.connect(
            lambda visible: self.question_tree.setVisible(bool(self._questions) or not visible)
        )
        left_layout.addWidget(self.grid_hint)
        self.structure_splitter = QSplitter(Qt.Orientation.Vertical)
        self.structure_splitter.setChildrenCollapsible(False)
        self.structure_splitter.setHandleWidth(6)
        self.structure_splitter.addWidget(self.question_grid)
        self.structure_splitter.addWidget(self.question_tree)
        self.structure_splitter.setSizes([200, 200])
        left_layout.addWidget(self.structure_splitter, 1)
        left_layout.addLayout(question_buttons)
        self.reset_button = QPushButton("Reset")
        self.reset_button.setObjectName("resetQuestionSetButton")
        reset_menu = QMenu(self.reset_button)
        self.reset_attempts_action = QAction("Reset attempt history", reset_menu)
        self.reset_attempts_action.setObjectName("resetAttemptHistoryAction")
        self.reset_attempts_action.triggered.connect(self._reset_attempt_history)
        self.reset_questions_action = QAction("Reset questions", reset_menu)
        self.reset_questions_action.setObjectName("resetQuestionsAction")
        self.reset_questions_action.triggered.connect(self._reset_questions)
        reset_menu.addAction(self.reset_attempts_action)
        reset_menu.addAction(self.reset_questions_action)
        self.reset_button.setMenu(reset_menu)
        self.reset_button.setAutoDefault(False)
        self.reset_button.setToolTip(
            "Reset tracking history or questions (confirmation required)"
        )

        self.question_note_edit = QPlainTextEdit()
        self.question_note_edit.setObjectName("questionNoteEdit")
        self.question_note_edit.setFixedHeight(70)
        self.question_note_edit.setPlaceholderText("Question note")
        self.question_note_edit.setAccessibleName("Question note")
        self.question_note_edit.textChanged.connect(self._save_question_note)
        self.bookmark_check = QCheckBox("Bookmarked")
        self.bookmark_check.setObjectName("bookmarkCheck")
        self.bookmark_check.toggled.connect(self._save_bookmark)
        self.selected_heading = heading("Selected question")
        self.selected_heading.setWordWrap(True)
        self.topic_list = QListWidget()
        self.topic_list.setObjectName("topicList")
        self.topic_list.setAccessibleName("Question labels")
        self.topic_list.setToolTip("Tick any labels to apply them. Untick a label to remove only that label.")
        self.topic_list.currentItemChanged.connect(self._topic_selection_changed)
        # One list supports both row selection for edits and checkboxes for assignment.
        self.assignment_list = self.topic_list
        self.topic_list.itemChanged.connect(self._assignment_changed)
        topic_buttons = QGridLayout()
        self.add_topic_button = self._button("Add", "addTopicButton", self._add_topic)
        self.rename_topic_button = self._button(
            "Rename", "renameTopicButton", self._rename_topic
        )
        self.delete_topic_button = self._button(
            "Delete", "deleteTopicButton", self._delete_topic
        )
        self.topic_up_button = self._button("Up", "moveTopicUpButton", self._topic_up)
        self.topic_down_button = self._button(
            "Down", "moveTopicDownButton", self._topic_down
        )
        self.topic_colour_button = self._button(
            "Colour", "topicColourButton", self._change_topic_colour
        )
        for index, button in enumerate(
            (
                self.add_topic_button,
                self.rename_topic_button,
                self.delete_topic_button,
                self.topic_up_button,
                self.topic_down_button,
                self.topic_colour_button,
            )
        ):
            topic_buttons.addWidget(button, index // 3, index % 3)

        self.assignment_heading = hint("")
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 0, 0, 0)
        right_layout.addWidget(self.selected_heading)
        right_layout.addWidget(self.question_note_edit)
        right_layout.addWidget(self.bookmark_check)
        right_layout.addSpacing(6)
        right_layout.addWidget(heading("Labels"))
        right_layout.addWidget(self.assignment_heading)
        right_layout.addWidget(self.topic_list, 1)
        right_layout.addLayout(topic_buttons)
        sizes = QHBoxLayout()
        self.label_font_size = QSpinBox()
        self.label_height = QSpinBox()
        for name, field, minimum, maximum in (
            ("Font", self.label_font_size, 6, 32), ("Height", self.label_height, 1, 96)
        ):
            field.setAccessibleName(f"Label {name.lower()}")
            field.setRange(minimum - 1, maximum)
            field.setSpecialValueText("Auto")
            field.setSuffix(" px")
            field.setToolTip("Auto uses the global Tracker appearance setting")
            field.setKeyboardTracking(False)
            field.valueChanged.connect(self._save_label_sizes)
            sizes.addWidget(QLabel(name))
            sizes.addWidget(field, 1)
        right_layout.addLayout(sizes)

        splitter = QSplitter()
        splitter.setHandleWidth(1)
        splitter.setChildrenCollapsible(False)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([550, 410])

        self.finish_setup_button = self._button(
            "Finish setup", "finishSetupButton", self._finish_setup
        )
        self.finish_setup_button.setVisible(
            question_set.setup_state is SetupState.NEEDS_SETUP
        )
        self.close_button = self._button("Close", "closeEditorButton", self.accept)
        primary(self.finish_setup_button)
        if question_set.setup_state is SetupState.READY:
            self.close_button.setDefault(True)
        final_buttons = QHBoxLayout()
        final_buttons.addWidget(self.reset_button)
        final_buttons.addWidget(hint("Changes save automatically."), 1)
        final_buttons.addWidget(self.close_button)
        final_buttons.addWidget(self.finish_setup_button)

        layout = dialog_layout(self, "Question setup")
        editor = QWidget()
        editor_layout = QVBoxLayout(editor)
        editor_layout.setContentsMargins(0, 0, 0, 0)
        editor_layout.addLayout(metadata)
        editor_layout.addWidget(divider())
        editor_layout.addWidget(splitter, 1)

        self.pdf_preview = None
        files = library_service.files_for_question_set(question_set_id, FileRole.MAIN) if library_service else ()
        if files:
            self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
            available = self.screen().availableGeometry()
            self.resize(min(1420, available.width() - 36), min(860, available.height() - 72))
            preview = self.pdf_preview = PdfPane(library_service, "setup", preview=True)
            preview.open_managed_file(files[0].id)
            self.finished.connect(preview.close)
            workspace = QSplitter()
            workspace.setObjectName("setupWorkspace")
            workspace.setChildrenCollapsible(False)
            workspace.setHandleWidth(7)
            workspace.addWidget(editor)
            workspace.addWidget(preview)
            workspace.setSizes([760, 600])
            layout.addWidget(workspace, 1)
            self.preview_toggle = QCheckBox("PDF preview")
            self.preview_toggle.setChecked(True)
            self.preview_toggle.toggled.connect(self._toggle_preview)
            final_buttons.insertWidget(2, self.preview_toggle)
            find = QShortcut(QKeySequence.StandardKey.Find, self)
            find.activated.connect(self._find_in_preview)
        else:
            layout.addWidget(editor, 1)
        layout.addWidget(divider())
        layout.addLayout(final_buttons)

        self._refresh_topics()
        self._refresh_questions()

    def _toggle_preview(self, visible):
        preview = self.pdf_preview
        bar = preview.pdf_view.verticalScrollBar()
        if not visible:
            self._preview_page = preview.current_page
            self._preview_offset = bar.value() / max(1, bar.maximum() + bar.pageStep())
            preview.hide()
            return

        def restore():
            if preview.isVisible():
                bar.setValue(round(self._preview_offset * (bar.maximum() + bar.pageStep())))
                if preview.current_page != self._preview_page:
                    preview.jump_to_page(self._preview_page + 1)

        preview.show()
        # The splitter recalculates the fitted page height after the show event.
        restore()
        QTimer.singleShot(0, preview, restore)

    def _find_in_preview(self):
        self.preview_toggle.setChecked(True)
        self.pdf_preview.show_find()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape and self.question_grid.draft.rows:
            self.question_grid.clear()
            event.accept()
            return
        # Enter in a PDF control must not activate the dialog's default button.
        if (self.pdf_preview and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and self.focusWidget() and self.pdf_preview.isAncestorOf(self.focusWidget())):
            event.accept()
            return
        super().keyPressEvent(event)

    def _button(
        self, text: str, object_name: str, callback: Callable[[], None]
    ) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName(object_name)
        button.setAutoDefault(False)
        button.clicked.connect(callback)
        return button

    def _refresh_questions(self, preferred_id: str | None = None) -> None:
        if preferred_id is None:
            preferred_id = self._selected_question_id()
        self._questions = self.service.list_questions(self.question_set_id)
        self.counters = self.service.question_counters(self.question_set_id)
        self.question_grid.reset_questions(self._questions, self.counters)
        self.question_tree.setVisible(bool(self._questions) or not self.grid_button.isChecked())
        children: dict[str | None, list[Question]] = defaultdict(list)
        for question in self._questions:
            children[question.parent_id].append(question)
        for siblings in children.values():
            siblings.sort(key=lambda item: item.sort_order)

        self.question_tree.clear()
        self._question_items = {}
        selected_item: QTreeWidgetItem | None = None

        def add_items(parent_item: QTreeWidgetItem | None, parent_id: str | None) -> None:
            nonlocal selected_item
            for question in children.get(parent_id, []):
                item = QTreeWidgetItem(
                    [visible_question_label(question.id, self._questions)]
                )
                item.setData(0, Qt.ItemDataRole.UserRole, question.id)
                self._question_items[question.id] = item
                if parent_item is None:
                    self.question_tree.addTopLevelItem(item)
                else:
                    parent_item.addChild(item)
                if question.id == preferred_id:
                    selected_item = item
                add_items(item, question.id)

        add_items(None, None)
        self._refresh_question_topic_badges()
        self.question_tree.expandAll()
        if selected_item is not None:
            self.question_tree.setCurrentItem(selected_item)
        elif self.question_tree.topLevelItemCount():
            self.question_tree.setCurrentItem(self.question_tree.topLevelItem(0))
        else:
            self._question_selected(None, None)

    def _refresh_topics(self, preferred_id: str | None = None) -> None:
        if preferred_id is None:
            preferred_id = self._selected_topic_id()
        self._topics = self.service.list_topics(self.question_set_id)
        self.topic_list.clear()
        selected_item: QListWidgetItem | None = None
        for topic in self._topics:
            item = QListWidgetItem(topic.title)
            item.setData(Qt.ItemDataRole.UserRole, topic.id)
            item.setIcon(swatch(topic.colour))
            self.topic_list.addItem(item)
            if topic.id == preferred_id:
                selected_item = item
        if selected_item is not None:
            self.topic_list.setCurrentItem(selected_item)
        elif self.topic_list.count():
            self.topic_list.setCurrentRow(0)
        else:
            self._topic_selection_changed(None, None)
        self._refresh_assignments()
        self._refresh_question_topic_badges()

    def _question_selected(
        self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None
    ) -> None:
        del previous
        selected_questions = self._selected_questions()
        question = (
            selected_questions[0] if len(selected_questions) == 1 else None
        )
        enabled = question is not None
        if enabled:
            self.selected_heading.setText(f"Question {visible_question_label(question.id, self._questions)}")
        elif selected_questions:
            self.selected_heading.setText(f"{len(selected_questions)} questions selected")
        else:
            self.selected_heading.setText("Select a question")
        for button in (
            self.add_sibling_action,
            self.add_child_action,
            self.rename_button,
            self.move_up_button,
            self.move_down_button,
            self.reparent_button,
            self.delete_button,
        ):
            button.setEnabled(enabled)
        self.question_note_edit.setEnabled(enabled)
        self.bookmark_check.setEnabled(enabled)
        self._loading_question_details = True
        try:
            if question is None:
                self.question_note_edit.clear()
                self.bookmark_check.setChecked(False)
            else:
                self.question_note_edit.setPlainText(question.note)
                types = self.service.list_bookmark_types()
                self.bookmark_check.setText(types[0].name if types else "No bookmark types")
                self.bookmark_check.setEnabled(bool(types))
                self.bookmark_check.setChecked(self.service.has_default_bookmark(question.id))
        finally:
            self._loading_question_details = False
        self._refresh_assignments()

    def _question_selection_changed(self) -> None:
        self._question_selected(self.question_tree.currentItem(), None)

    def _topic_selection_changed(
        self, current: QListWidgetItem | None, previous: QListWidgetItem | None
    ) -> None:
        del previous
        enabled = self._selected_topic_id() is not None
        self.rename_topic_button.setEnabled(enabled)
        self.delete_topic_button.setEnabled(enabled)
        row = self.topic_list.currentRow()
        self.topic_up_button.setEnabled(row > 0)
        self.topic_down_button.setEnabled(0 <= row < self.topic_list.count() - 1)
        self.topic_colour_button.setEnabled(enabled)
        topic = self._topics[row] if enabled else None
        for field, value in ((self.label_font_size, topic.font_size if topic else None),
                             (self.label_height, topic.band_height if topic else None)):
            with QSignalBlocker(field):
                field.setEnabled(enabled)
                field.setValue(value or field.minimum())

    def _save_label_sizes(self):
        row = self.topic_list.currentRow()
        if row < 0:
            return

        def size(field):
            return None if field.value() == field.minimum() else field.value()

        updated = self._run(lambda: self.service.set_topic_sizes(
            self._topics[row].id, size(self.label_font_size), size(self.label_height)
        ))
        if updated:
            self._topics = tuple(updated if t.id == updated.id else t for t in self._topics)

    def _refresh_assignments(self) -> None:
        selected_ids = self._selected_question_ids()
        selected_leaf_ids = self.service.effective_leaf_question_ids(
            self.question_set_id, selected_ids
        )
        assignable = bool(selected_leaf_ids)
        assignments = (
            {
                question_id: set(self.service.topic_ids_for_question(question_id))
                for question_id in selected_leaf_ids
            }
            if assignable
            else {}
        )
        with QSignalBlocker(self.topic_list):
            for index, topic in enumerate(self._topics):
                item = self.topic_list.item(index)
                flag = Qt.ItemFlag.ItemIsUserCheckable
                item.setFlags(item.flags() | flag if assignable else item.flags() & ~flag)
                if not assignable:
                    item.setData(Qt.ItemDataRole.CheckStateRole, None)
                    continue
                assigned_count = sum(topic.id in assigned for assigned in assignments.values())
                if assigned_count == len(selected_leaf_ids):
                    state = Qt.CheckState.Checked
                elif assigned_count:
                    state = Qt.CheckState.PartiallyChecked
                else:
                    state = Qt.CheckState.Unchecked
                item.setCheckState(state)
        if not self._topics:
            text = "Add a label to group questions by topic."
        elif not assignable:
            text = "Select questions to assign a label."
        else:
            n = len(selected_leaf_ids)
            target = "this question" if n == 1 else f"{n} questions"
            text = f"Tick labels for {target}. Select a row to edit it."
        self.assignment_heading.setText(text)

    def _edit_counters(self):
        dialog = CounterDialog(self.service, self.question_set_id, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._refresh_questions()

    def _suggest_label(self, parent_id):
        level = question_depth(parent_id, self._questions) if parent_id else 0
        if level >= len(self.counters):
            return ""
        used = (q.local_label for q in self._questions if q.parent_id == parent_id)
        choices = self.counters[level].available(1, used)
        return choices[0] if choices else ""

    def _add_root(self) -> None:
        label = self._ask_text("Add root question", "Local label", self._suggest_label(None))
        if label is None:
            return
        self._run_question_action(
            lambda: self.service.create_question(self.question_set_id, label)
        )

    def _add_grid_questions(self, counts):
        questions = self._run(lambda: self.service.append_question_structure(self.question_set_id, counts))
        if questions is not None:
            new_root = next(q.id for q in questions if q.parent_id is None and q.id not in self._question_items)
            self._refresh_questions(new_root)
            self.question_tree.scrollToItem(self._question_items[new_root])

    def _quick_build(self) -> None:
        dialog = QuickBuilderDialog(self.service, self.question_set_id, self)
        if self.pdf_preview and self.pdf_preview.isVisible():
            # Leave the document readable alongside the numeric builder.
            position = self.display_name_edit.mapToGlobal(self.display_name_edit.rect().topLeft())
            position.setX(self.question_tree.mapToGlobal(self.question_tree.rect().topLeft()).x())
            dialog.move(position)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self._refresh_questions()

    def _add_sibling(self) -> None:
        question_id = self._selected_question_id()
        if question_id is None:
            return
        parent_id = self.service.get_question(question_id).parent_id
        label = self._ask_text("Add sibling question", "Local label", self._suggest_label(parent_id))
        if label is None:
            return
        self._run_question_action(lambda: self.service.add_sibling(question_id, label))

    def _add_child(self) -> None:
        question_id = self._selected_question_id()
        if question_id is None:
            return
        label = self._ask_text("Add child question", "Local label", self._suggest_label(question_id))
        if label is None:
            return
        self._run_question_action(lambda: self.service.add_child(question_id, label))

    def _rename(self) -> None:
        question_id = self._selected_question_id()
        if question_id is None:
            return
        question = self.service.get_question(question_id)
        label = self._ask_text(
            "Rename question", "Local label", question.local_label
        )
        if label is None:
            return
        self._run_question_action(
            lambda: self.service.rename_question(question_id, label)
        )

    def _move_up(self) -> None:
        self._move_selected_question(-1)

    def _move_down(self) -> None:
        self._move_selected_question(1)

    def _move_selected_question(self, offset: int) -> None:
        question_id = self._selected_question_id()
        if question_id is None:
            return
        question = self.service.get_question(question_id)
        siblings = sorted(
            (
                item
                for item in self._questions
                if item.parent_id == question.parent_id
            ),
            key=lambda item: item.sort_order,
        )
        target_index = siblings.index(question) + offset
        if target_index < 0 or target_index >= len(siblings):
            return
        self._run_question_action(
            lambda: self.service.reorder_question(question_id, target_index)
        )

    def _reparent(self) -> None:
        question_id = self._selected_question_id()
        if question_id is None:
            return
        question = self.service.get_question(question_id)
        options: list[tuple[str, str | None]] = [("Top level", None)]
        options.extend(
            (
                f"{visible_question_label(item.id, self._questions)} [{item.id[:8]}]",
                item.id,
            )
            for item in self._questions
            if item.id != question_id
        )
        chosen, accepted = QInputDialog.getItem(
            self,
            "Change question parent",
            "New parent",
            [label for label, _ in options],
            editable=False,
        )
        if not accepted:
            return
        new_parent_id = dict(options)[chosen]
        if new_parent_id == question.parent_id:
            return
        self._run_with_note_conflict(
            lambda policy: self.service.reparent_question(
                question_id, new_parent_id, note_conflict_policy=policy
            ),
            preferred_id=question_id,
        )

    def _delete(self) -> None:
        question_id = self._selected_question_id()
        if question_id is None:
            return
        if not self.service.question_subtree_has_tracking_data(question_id):
            response = QMessageBox.question(
                self,
                "Delete question",
                "Delete this question and all of its children?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            if response == QMessageBox.StandardButton.Yes:
                self._run_question_action(
                    lambda: self.service.delete_question_permanently(question_id),
                    preferred_id=None,
                )
            return

        prompt = QMessageBox(self)
        prompt.setIcon(QMessageBox.Icon.Warning)
        prompt.setWindowTitle("Delete question with history")
        prompt.setText(
            "This question or one of its children has notes, bookmarks, topics, "
            "or attempts. Choose what to do with that history."
        )
        permanent = prompt.addButton(
            "Delete permanently", QMessageBox.ButtonRole.DestructiveRole
        )
        move = prompt.addButton("Move history", QMessageBox.ButtonRole.ActionRole)
        cancel = prompt.addButton(QMessageBox.StandardButton.Cancel)
        prompt.setDefaultButton(cancel)
        prompt.setEscapeButton(cancel)
        prompt.exec()
        if prompt.clickedButton() is permanent:
            self._run_question_action(
                lambda: self.service.delete_question_permanently(question_id),
                preferred_id=None,
            )
        elif prompt.clickedButton() is move:
            self._move_history_and_delete(question_id)

    def _move_history_and_delete(self, question_id: str) -> None:
        targets = self.service.compatible_history_targets(question_id)
        if not targets:
            QMessageBox.warning(
                self,
                "Cannot move history",
                "There is no compatible leaf question outside this question subtree.",
            )
            return
        options = {
            f"{visible_question_label(target.id, self._questions)} [{target.id[:8]}]": target.id
            for target in targets
        }
        chosen, accepted = QInputDialog.getItem(
            self,
            "Move question history",
            "Destination leaf",
            list(options),
            editable=False,
        )
        if not accepted:
            return
        target_id = options[chosen]
        self._run_with_note_conflict(
            lambda policy: self.service.delete_question_and_move_history(
                question_id, target_id, note_conflict_policy=policy
            ),
            preferred_id=target_id,
        )

    def _save_display_name(self) -> None:
        current = self.service.get_question_set(self.question_set_id)
        if self.display_name_edit.text().strip() == current.display_name:
            return
        saved = self._run(
            lambda: self.service.rename_question_set(
                self.question_set_id, self.display_name_edit.text()
            )
        )
        if saved is None:
            self.display_name_edit.setText(current.display_name)
            return
        self.display_name_edit.setText(saved.display_name)
        self.setWindowTitle(f"Question setup — {saved.display_name}")

    def _save_general_note(self) -> None:
        self._run(
            lambda: self.service.set_question_set_note(
                self.question_set_id, self.general_note_edit.toPlainText()
            )
        )

    def _save_question_note(self) -> None:
        if self._loading_question_details:
            return
        question_id = self._selected_question_id()
        if question_id is None:
            return
        saved = self._run(
            lambda: self.service.set_question_note(
                question_id, self.question_note_edit.toPlainText()
            )
        )
        if isinstance(saved, Question):
            self._replace_cached_question(saved)

    def _save_bookmark(self, checked: bool) -> None:
        if self._loading_question_details:
            return
        question_id = self._selected_question_id()
        if question_id is None:
            return
        current = next(
            question for question in self._questions if question.id == question_id
        )
        if self.service.has_default_bookmark(question_id) == checked:
            return
        saved = self._run(lambda: self.service.set_question_bookmark(question_id, checked))
        if isinstance(saved, Question):
            self._replace_cached_question(saved)
            return
        self._loading_question_details = True
        try:
            self.bookmark_check.setChecked(self.service.has_default_bookmark(current.id))
        finally:
            self._loading_question_details = False

    def _add_topic(self) -> None:
        title = self._ask_text("Add label", "Title")
        if title is None:
            return
        topic = self._run(lambda: self.service.create_topic(self.question_set_id, title))
        if topic is not None:
            self._refresh_topics(topic.id)

    def _rename_topic(self) -> None:
        topic_id = self._selected_topic_id()
        if topic_id is None:
            return
        topic = self.service.get_topic(topic_id)
        title = self._ask_text("Rename label", "Title", topic.title)
        if title is None:
            return
        if self._run(lambda: self.service.rename_topic(topic_id, title)) is not None:
            self._refresh_topics(topic_id)

    def _delete_topic(self) -> None:
        topic_id = self._selected_topic_id()
        if topic_id is None:
            return
        if (
            QMessageBox.question(
                self,
                "Delete label",
                "Delete this label and remove all of its assignments?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        if self._run(lambda: self.service.delete_topic(topic_id), none_is_success=True):
            self._refresh_topics()

    def _topic_up(self) -> None:
        self._move_topic(-1)

    def _topic_down(self) -> None:
        self._move_topic(1)

    def _move_topic(self, offset: int) -> None:
        topic_id = self._selected_topic_id()
        if topic_id is None:
            return
        topic = self.service.get_topic(topic_id)
        target_index = topic.sort_order + offset
        if target_index < 0 or target_index >= len(self._topics):
            return
        if self._run(lambda: self.service.reorder_topic(topic_id, target_index)) is not None:
            self._refresh_topics(topic_id)

    def _change_topic_colour(self) -> None:
        topic_id = self._selected_topic_id()
        if topic_id is None:
            return
        topic = self.service.get_topic(topic_id)
        chosen = QColorDialog.getColor(
            QColor(topic.colour), self, "Choose topic colour"
        )
        if not chosen.isValid():
            return
        colour = chosen.name(QColor.NameFormat.HexRgb).upper()
        if colour == topic.colour:
            return
        if self._run(
            lambda: self.service.set_topic_colour(topic_id, colour)
        ) is not None:
            self._refresh_topics(topic_id)

    def _assignment_changed(self, item: QListWidgetItem) -> None:
        question_ids = self.service.effective_leaf_question_ids(
            self.question_set_id, self._selected_question_ids()
        )
        if not question_ids:
            return
        topic_id = str(item.data(Qt.ItemDataRole.UserRole))
        assigned = item.checkState() == Qt.CheckState.Checked
        operation = lambda: self.service.set_topic_assignments(question_ids, topic_id, assigned)
        if self._run(operation, none_is_success=True) is False:
            self._refresh_assignments()
            return
        self._refresh_assignments()
        self._refresh_question_topic_badges()

    def _reset_attempt_history(self, checked: bool = False) -> None:
        del checked
        if (
            QMessageBox.question(
                self,
                "Reset attempt history",
                "Permanently delete every attempt and attempt note for this "
                "question set? Questions, bookmarks, question notes, topics, "
                "and files will be preserved.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self._run(
            lambda: self.service.reset_attempt_history(self.question_set_id),
            none_is_success=True,
        )

    def _reset_questions(self, checked: bool = False) -> None:
        del checked
        response = QMessageBox.warning(
            self,
            "Reset questions",
            "Permanently delete the complete question hierarchy, all attempt "
            "history, question notes, bookmarks, and topic assignments? The "
            "question set, its files, metadata, and topic definitions will be "
            "preserved. This cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if response != QMessageBox.StandardButton.Yes:
            return
        reset = self._run(
            lambda: self.service.reset_questions(self.question_set_id)
        )
        if reset is None:
            return
        self.finish_setup_button.setVisible(True)
        self.finish_setup_button.setDefault(True)
        self._refresh_questions()
        self._refresh_topics()

    def _finish_setup(self) -> None:
        saved = self._run(
            lambda: self.service.finish_question_set_setup(self.question_set_id)
        )
        if saved is not None:
            self.accept()

    def _replace_cached_question(self, updated: Question) -> None:
        self._questions = tuple(
            updated if question.id == updated.id else question
            for question in self._questions
        )

    def _refresh_question_topic_badges(self) -> None:
        if not self._question_items:
            return
        leaf_ids = {
            question.id for question in self.service.leaf_questions(self.question_set_id)
        }
        topics_by_id = {topic.id: topic for topic in self._topics}
        for question_id, item in self._question_items.items():
            existing = self.question_tree.itemWidget(item, 1)
            if existing is not None:
                self.question_tree.removeItemWidget(item, 1)
                existing.setParent(None)
                existing.deleteLater()
            if question_id not in leaf_ids:
                continue
            topics = tuple(
                topics_by_id[topic_id]
                for topic_id in self.service.topic_ids_for_question(question_id)
                if topic_id in topics_by_id
            )
            if not topics:
                continue
            container = QWidget()
            badges = QHBoxLayout(container)
            badges.setContentsMargins(2, 0, 2, 0)
            badges.setSpacing(3)
            for topic in sorted(topics, key=lambda value: value.sort_order):
                badge = QLabel(topic.title)
                badge.setTextFormat(Qt.TextFormat.PlainText)
                badge.setObjectName(f"topicBadge-{question_id}-{topic.id}")
                badge.setStyleSheet(
                    f"background: {topic.colour}; "
                    f"color: {contrasting_text_colour(topic.colour)}; "
                    "border-radius: 5px; padding: 1px 4px;"
                )
                badge.setToolTip(topic.title)
                badges.addWidget(badge)
            badges.addStretch()
            self.question_tree.setItemWidget(item, 1, container)

    def _run_question_action(
        self,
        operation: Callable[[], object],
        preferred_id: str | None = None,
    ) -> None:
        result = self._run(operation, none_is_success=True)
        if result is False:
            return
        result_id = getattr(result, "id", preferred_id)
        self._refresh_topics()
        self._refresh_questions(result_id)

    def _run_with_note_conflict(
        self,
        operation: Callable[[NoteConflictPolicy | None], object],
        *,
        preferred_id: str | None,
    ) -> None:
        try:
            result = operation(None)
        except ValidationError as error:
            if "note conflict policy is required" not in str(error):
                self._show_error(error)
                return
            policy = self._ask_note_conflict_policy()
            if policy is None:
                return
            result = self._run(lambda: operation(policy), none_is_success=True)
            if result is False:
                return
        except (TrackingError, QuestionStructureError) as error:
            self._show_error(error)
            return
        result_id = getattr(result, "id", preferred_id)
        self._refresh_topics()
        self._refresh_questions(result_id)

    def _ask_note_conflict_policy(self) -> NoteConflictPolicy | None:
        labels = {
            "Keep destination note": NoteConflictPolicy.KEEP_TARGET,
            "Use source note": NoteConflictPolicy.USE_SOURCE,
            "Combine both notes": NoteConflictPolicy.COMBINE,
        }
        chosen, accepted = QInputDialog.getItem(
            self,
            "Resolve note conflict",
            "Both questions have notes",
            list(labels),
            editable=False,
        )
        return labels[chosen] if accepted else None

    def _run(
        self, operation: Callable[[], object], *, none_is_success: bool = False
    ) -> object | bool | None:
        try:
            result = operation()
            return True if none_is_success and result is None else result
        except (TrackingError, QuestionStructureError) as error:
            self._show_error(error)
            return False if none_is_success else None

    def _show_error(self, error: Exception) -> None:
        QMessageBox.warning(self, "Question Tracker", str(error))

    def _ask_text(self, title: str, label: str, value: str = "") -> str | None:
        text, accepted = QInputDialog.getText(self, title, label, text=value)
        return text if accepted else None

    def _selected_question_id(self) -> str | None:
        selected_ids = self._selected_question_ids()
        return selected_ids[0] if len(selected_ids) == 1 else None

    def _selected_question_ids(self) -> tuple[str, ...]:
        return tuple(
            str(item.data(0, Qt.ItemDataRole.UserRole))
            for item in self.question_tree.selectedItems()
        )

    def _selected_questions(self) -> tuple[Question, ...]:
        selected_ids = set(self._selected_question_ids())
        return tuple(
            question for question in self._questions if question.id in selected_ids
        )

    def _selected_topic_id(self) -> str | None:
        item = self.topic_list.currentItem()
        if item is None:
            return None
        return str(item.data(Qt.ItemDataRole.UserRole))
