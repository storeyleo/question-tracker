"""Review the latest results without changing the underlying attempts."""
from dataclasses import dataclass

from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (
    QComboBox, QGridLayout, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit,
    QPushButton, QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from question_tracker.application.review_service import (
    ProgressCounts, ReviewFilter, ReviewOrder, ReviewScope, ReviewService,
)
from question_tracker.ui.tracker import ATTEMPT_STYLES


@dataclass(frozen=True)
class ReviewView:
    question_set_id: str | None = None
    order: ReviewOrder = ReviewOrder.SHEET
    question_id: str | None = None
    expanded: bool = False


def _combo(name):
    combo = QComboBox()
    combo.setAccessibleName(name)
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(4)
    return combo


def _table(name, headings):
    table = QTreeWidget()
    table.setObjectName("reviewTable")
    table.setAccessibleName(name)
    table.setRootIsDecorated(False)
    table.setUniformRowHeights(True)
    table.setHeaderLabels(headings)
    header = table.header()
    header.setStretchLastSection(False)
    header.setSectionsMovable(False)
    header.setMinimumSectionSize(82)
    header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    return table


class Distribution(QWidget):
    """Widths represent mutually exclusive latest results, including untouched questions."""

    def __init__(self):
        super().__init__()
        self.setFixedHeight(7)
        self.counts = ProgressCounts()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.palette().color(QPalette.ColorRole.Mid))
        if self.counts.total:
            count = left = 0
            for status, style in ATTEMPT_STYLES.items():
                count += getattr(self.counts, status.value)
                right = round(self.width() * count / self.counts.total)
                painter.fillRect(left, 0, right - left, self.height(), QColor(style.colour))
                left = right
        painter.end()


class ReviewScreen(QWidget):
    def __init__(self, service: ReviewService, *, open_tracker, open_marking,
                 initial_module=None, initial_filter=ReviewFilter.REATTEMPT,
                 view=ReviewView(), parent=None):
        super().__init__(parent)
        self.setObjectName("reviewScreen")
        self.service = service
        self.open_tracker = open_tracker
        self.open_marking = open_marking
        self.summaries = ()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 16, 24, 16)
        layout.setSpacing(10)

        header = QHBoxLayout()
        heading = QLabel("Review")
        heading.setObjectName("reviewHeading")
        header.addWidget(heading)
        header.addSpacing(6)
        self.scope_combo = QComboBox()
        self.scope_combo.setObjectName("reviewScopeCombo")
        self.scope_combo.setAccessibleName("Review by")
        self.scope_combo.setToolTip("Review by module, subject or year. Subjects are module groups on Home.")
        header.addWidget(self.scope_combo)
        self.module_combo = _combo("Module")
        self.module_combo.setObjectName("reviewModuleCombo")
        header.addWidget(self.module_combo, 1)
        self.refresh_button = QPushButton("Refresh")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)
        layout.addLayout(header)

        overview = QHBoxLayout()
        self.progress_label = QLabel()
        self.progress_label.setWordWrap(True)
        overview.addWidget(self.progress_label, 1)
        self.breakdown_button = QPushButton("By question set")
        self.breakdown_button.setCheckable(True)
        overview.addWidget(self.breakdown_button)
        layout.addLayout(overview)
        self.distribution = Distribution()
        layout.addWidget(self.distribution)

        self.legend = QGridLayout()
        self.legend.setSpacing(4)
        self.status_buttons = {}
        self.icons = {}
        for status, style in ATTEMPT_STYLES.items():
            pixmap = QPixmap(12, 12)
            pixmap.fill(QColor(style.colour))
            self.icons[ReviewFilter[status.name]] = QIcon(pixmap)
        for key in (*self.icons, ReviewFilter.UNATTEMPTED, ReviewFilter.BOOKMARKED):
            button = QPushButton()
            button.setObjectName("reviewStatus")
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if key in self.icons:
                button.setIcon(self.icons[key])
                button.setIconSize(QSize(11, 11))
            button.clicked.connect(lambda checked, k=key: self._choose_filter(k if checked else ReviewFilter.ALL))
            self.status_buttons[key] = button
        self._layout_legend(6)
        layout.addLayout(self.legend)

        self.breakdown = _table("Progress by question set", (
            "Question set", "Type", "Attempted", "Mastered", "Progress",
        ))
        self.breakdown.setMaximumHeight(160)
        self.breakdown.setMinimumHeight(84)
        self.breakdown.setVisible(False)
        self.breakdown_button.toggled.connect(self.breakdown.setVisible)
        self.breakdown_button.setChecked(view.expanded)
        layout.addWidget(self.breakdown)

        filters = QHBoxLayout()
        self.set_combo = _combo("Question set")
        self.filter_combo = _combo("Review filter")
        self.order_combo = _combo("Sort questions")
        for order in ReviewOrder:
            self.order_combo.addItem(order.value, order)
        self.order_combo.setCurrentIndex(self.order_combo.findData(view.order))
        self.order_combo.setMinimumWidth(125)
        self.order_combo.setMaximumWidth(155)
        self.filter_combo.setMaximumWidth(245)
        self.result_count = QLabel()
        self.result_count.setObjectName("reviewCount")
        self.filters = filters
        scope = QHBoxLayout()
        scope.addWidget(self.set_combo, 3)
        scope.addWidget(self.filter_combo, 2)
        filters.addLayout(scope, 1)
        order = QHBoxLayout()
        order.addWidget(self.order_combo)
        self.selected_date = QLabel()
        self.selected_date.setAccessibleName("Latest attempt on selected question")
        self.selected_date.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.selected_date.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        order.addWidget(self.selected_date, 2)
        order.addWidget(self.result_count, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        filters.addLayout(order)
        layout.addLayout(filters)

        self.review_list = _table("Questions", (
            "Question set", "Question", "Latest result", "Bookmarks", "Latest attempt",
        ))
        self.review_list.setIconSize(QSize(11, 11))
        self.review_list.setMinimumHeight(90)
        self.review_list.currentItemChanged.connect(self._selection_changed)
        self.review_list.itemActivated.connect(lambda *_: self._open(self.open_tracker))
        layout.addWidget(self.review_list, 1)
        self.empty_label = QLabel()
        self.empty_label.setObjectName("reviewEmpty")
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setWordWrap(True)
        layout.addWidget(self.empty_label, 1)

        footer = QHBoxLayout()
        self.notes = QPlainTextEdit()
        self.notes.setAccessibleName("Selected question and latest attempt notes")
        self.notes.setReadOnly(True)
        self.notes.setFixedHeight(60)
        self.notes.setPlaceholderText("No notes for this question")
        footer.addWidget(self.notes, 1)
        self.tracker_button = QPushButton("Open in Tracker")
        self.marking_button = QPushButton("Open in Marking")
        self.tracker_button.clicked.connect(lambda: self._open(self.open_tracker))
        self.marking_button.clicked.connect(lambda: self._open(self.open_marking))
        footer.addWidget(self.tracker_button)
        footer.addWidget(self.marking_button)
        layout.addLayout(footer)

        self._load(initial_module, initial_filter, view)
        self.scope_combo.currentTextChanged.connect(self._change_scope)
        self.module_combo.currentIndexChanged.connect(self._render_module)
        self.set_combo.currentIndexChanged.connect(self._render_items)
        self.filter_combo.currentIndexChanged.connect(self._render_items)
        self.order_combo.currentIndexChanged.connect(self._render_items)
        self.breakdown.currentItemChanged.connect(self._select_set)

    def _layout_legend(self, columns):
        self.legend_columns = columns
        for index, button in enumerate(self.status_buttons.values()):
            self.legend.addWidget(button, index // columns, index % columns)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        narrow = self.width() < 620
        self.filters.setDirection(
            QHBoxLayout.Direction.TopToBottom if narrow else QHBoxLayout.Direction.LeftToRight
        )
        margin = 12 if narrow else 24
        self.layout().setContentsMargins(margin, 12 if narrow else 16, margin, 12 if narrow else 16)
        self.layout().setSpacing(6 if narrow else 10)
        button_width = max(button.sizeHint().width() for button in self.status_buttons.values())
        available = self.width() - margin * 2
        columns = 6 if available >= max(792, 6 * (button_width + 4)) else 3
        if available < 3 * (button_width + 4):
            columns = 2
        if columns != self.legend_columns:
            self._layout_legend(columns)
        self.selected_date.setVisible(narrow)
        self.review_list.setColumnHidden(4, narrow)
        self.review_list.header().setMinimumSectionSize(74 if narrow else 82)
        small = self.width() < 820
        self.review_list.setColumnWidth(1, 80 if narrow else 92 if small else 120)
        self.review_list.setColumnWidth(2, 108 if narrow else 122 if small else 158)
        self.review_list.setColumnWidth(3, 90 if narrow else 105 if small else 170)
        self.review_list.setColumnWidth(4, 146 if small else 180)
        self.breakdown.setColumnHidden(1, narrow and self.scope_combo.currentText() != "Module")
        self.breakdown.setColumnWidth(1, 113)
        self.breakdown.setColumnWidth(2, 84 if narrow else 100)
        self.breakdown.setColumnWidth(3, 82 if narrow else 100)
        self.breakdown.setColumnWidth(4, 98 if narrow else 112)

    def destination_args(self):
        row = self.review_list.currentItem()
        view = ReviewView(
            self.set_combo.currentData(), ReviewOrder(self.order_combo.currentData()),
            row.data(0, Qt.ItemDataRole.UserRole).question.id if row else None,
            self.breakdown_button.isChecked(),
        )
        return self.module_combo.currentData(), self.filter_combo.currentData(), view

    def refresh(self):
        self._load(*self.destination_args())

    def _load(self, module, selected_filter, view):
        self.scopes = self.service.review_scopes()
        self.bookmarks = {item.id: item.name for item in self.service.list_bookmark_types()}
        level = "Module"
        if isinstance(module, ReviewScope):
            level = "Subject" if module.group_id else "Year"
            if not any(s.module == module for s in self.scopes[level]):
                # A removed or emptied group no longer identifies a subject.
                level = "Year" if self.scopes["Year"] else "Module"
                module = ReviewScope(module.year_name)
        with QSignalBlocker(self.scope_combo):
            self.scope_combo.clear()
            for index, (name, choices) in enumerate(self.scopes.items()):
                self.scope_combo.addItem(name)
                self.scope_combo.model().item(index).setEnabled(bool(choices))
            self.scope_combo.setCurrentText(level)
        self._set_choices(level, module)
        with QSignalBlocker(self.filter_combo):
            self.filter_combo.clear()
            for key in ReviewFilter:
                label = "Needs reattempt" if key == ReviewFilter.REATTEMPT else key.value
                self.filter_combo.addItem(self.icons.get(key, QIcon()), label, key)
            for type_id, name in self.bookmarks.items():
                self.filter_combo.addItem(f"Bookmark: {name}", f"bookmark:{type_id}")
            index = self.filter_combo.findData(selected_filter)
            if index < 0:
                index = self.filter_combo.findData(ReviewFilter.BOOKMARKED)
            self.filter_combo.setCurrentIndex(index)
        self._render_module(view=view)

    def _change_scope(self, level):
        summary = self._summary()
        row = self.review_list.currentItem()
        module = row.data(0, Qt.ItemDataRole.UserRole).module if row else None
        if not module and summary:
            module = summary.members[0].module if summary.members else summary.module
        self._set_choices(level, module)
        self._render_module()

    def _set_choices(self, level, target):
        self.summaries = self.scopes[level]
        self.module_combo.setAccessibleName(level)
        selected = None
        with QSignalBlocker(self.module_combo):
            self.module_combo.clear()
            for index, summary in enumerate(self.summaries):
                key = summary.module
                if isinstance(key, ReviewScope):
                    label = f"{key.year_name} / {key.group_name}" if key.group_id else key.year_name
                else:
                    label = f"{key.year_name} / {key.module_name}" if key else "Unassigned"
                self.module_combo.addItem(label, key)
                if key == target or any(member.module == target for member in summary.members):
                    selected = index
                elif selected is None and target and key and target.year_name == key.year_name:
                    selected = index
            self.module_combo.setCurrentIndex((selected or 0) if self.summaries else -1)

    def _summary(self):
        index = self.module_combo.currentIndex()
        return self.summaries[index] if 0 <= index < len(self.summaries) else None

    def _render_module(self, *_, view=ReviewView()):
        summary = self._summary()
        self.module_combo.setToolTip(self.module_combo.currentText())
        counts = summary.counts if summary else ProgressCounts()
        progress = f"{counts.attempted} of {counts.total} attempted     ·     {counts.mastered} mastered"
        combined = bool(summary and summary.members)
        if combined:
            size = len(summary.members)
            progress += f"     ·     {size} module" + ("s" if size != 1 else "")
        self.breakdown_button.setText("By module" if combined else "By question set")
        self.breakdown.setAccessibleName("Progress by module and question set" if combined else "Progress by question set")
        self.breakdown.setRootIsDecorated(combined)
        self.breakdown.setColumnHidden(1, self.width() < 620 and combined)
        self.breakdown.headerItem().setText(0, "Module / Question set" if combined else "Question set")
        self.review_list.headerItem().setText(0, "Module / Question set" if combined else "Question set")
        if summary and summary.needs_setup:
            progress += f"     ·     Needs setup ({summary.needs_setup} excluded)"
        self.progress_label.setText(progress if summary else "No question sets")
        self.distribution.counts = counts
        self.distribution.update()
        for key, button in self.status_buttons.items():
            button.setText(f"{key.value}  {getattr(counts, key.name.lower())}")
            button.setToolTip(f"Filter by {key.value.lower()} • counts cover the whole {self.scope_combo.currentText().lower()}")
            button.setEnabled(bool(counts.total))
        has_sets = bool(summary and (summary.question_sets or combined))
        self.breakdown_button.setEnabled(has_sets)
        if not has_sets:
            self.breakdown_button.setChecked(False)
        with QSignalBlocker(self.set_combo), QSignalBlocker(self.breakdown):
            self.breakdown.clear()
            self.set_combo.clear()
            self.set_combo.addItem("All question sets", None)
            self.sheet_labels = {}
            self.sheet_rows = []
            if summary:
                for member in summary.members or (summary,):
                    self._add_breakdown(member, combined)
            self.set_combo.setCurrentIndex(max(0, self.set_combo.findData(view.question_set_id)))
        self._render_items(question_id=view.question_id)

    def _add_breakdown(self, member, combined):
        parent = self.breakdown.invisibleRootItem()
        prefix = ""
        if combined:
            prefix = member.module.module_name
            counts = member.counts
            if member.needs_setup:
                state = f"{member.needs_setup} pending"
            elif not counts.total:
                state = "No questions"
            elif all(sheet.progress.mastered for sheet in member.question_sets):
                state = "Mastered"
            elif all(sheet.progress.complete for sheet in member.question_sets):
                state = "Complete"
            else:
                state = "In progress" if counts.attempted else "Unattempted"
            parent = QTreeWidgetItem((
                prefix, "Module", f"{counts.attempted} / {counts.total}",
                f"{counts.mastered} / {counts.total}", state,
            ))
            parent.setFlags(parent.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            parent.setToolTip(0, prefix)
            font = parent.font(0)
            font.setBold(True)
            parent.setFont(0, font)
            self.breakdown.addTopLevelItem(parent)
        for item in member.question_sets:
            sheet = item.question_set
            label = f"{prefix} / {sheet.display_name}" if prefix else sheet.display_name
            self.sheet_labels[sheet.id] = label
            self.set_combo.addItem(label, sheet.id)
            if item.progress.mastered:
                state = "Mastered"
            elif item.progress.complete:
                state = "Complete"
            elif item.counts.attempted:
                state = "In progress"
            else:
                state = "Unattempted" if item.counts.total else "No questions"
            row = QTreeWidgetItem((
                sheet.display_name, sheet.kind.value.replace("_", " ").title(),
                f"{item.counts.attempted} / {item.counts.total}",
                f"{item.counts.mastered} / {item.counts.total}",
                state,
            ))
            row.setToolTip(0, label)
            row.setData(0, Qt.ItemDataRole.UserRole, sheet.id)
            parent.addChild(row)
            self.sheet_rows.append(row)

    def _select_set(self, row, previous):
        if row and row.data(0, Qt.ItemDataRole.UserRole):
            self.set_combo.setCurrentIndex(self.set_combo.findData(row.data(0, Qt.ItemDataRole.UserRole)))

    def _choose_filter(self, key):
        self.filter_combo.setCurrentIndex(self.filter_combo.findData(key))

    def _render_items(self, *_, question_id=None):
        current = self.review_list.currentItem()
        if question_id is None and current:
            question_id = current.data(0, Qt.ItemDataRole.UserRole).question.id
        summary = self._summary()
        selected_filter = self.filter_combo.currentData()
        for key, button in self.status_buttons.items():
            button.setChecked(key == selected_filter)
        for combo in (self.set_combo, self.filter_combo, self.order_combo):
            combo.setToolTip(combo.currentText())
            combo.setEnabled(bool(summary and summary.counts.total))
        with QSignalBlocker(self.breakdown):
            index = self.set_combo.currentIndex() - 1
            row = self.sheet_rows[index] if index >= 0 else None
            if row and row.parent():
                row.parent().setExpanded(True)
            self.breakdown.setCurrentItem(row)
        items = summary.review_items(
            selected_filter, question_set_id=self.set_combo.currentData(),
            order=self.order_combo.currentData(),
        ) if summary else ()
        self.result_count.setText(f"{len(items)} question" + ("" if len(items) == 1 else "s"))
        with QSignalBlocker(self.review_list):
            self.review_list.clear()
            selected = None
            for item in items:
                latest = item.latest
                key = ReviewFilter[latest.status.name] if latest else ReviewFilter.UNATTEMPTED
                names = ", ".join(name for i, name in self.bookmarks.items() if i in item.bookmark_type_ids)
                row = QTreeWidgetItem((
                    self.sheet_labels[item.question_set.id], item.label, key.value, names,
                    latest.timestamp.astimezone().strftime("%d %b %Y  %H:%M") if latest else "—",
                ))
                row.setData(0, Qt.ItemDataRole.UserRole, item)
                row.setToolTip(2, f"{key.value}   {row.text(4)}")
                for column in (0, 1, 3):
                    row.setToolTip(column, row.text(column))
                if key in self.icons:
                    row.setIcon(2, self.icons[key])
                self.review_list.addTopLevelItem(row)
                if item.question.id == question_id:
                    selected = row
            if items:
                self.review_list.setCurrentItem(selected or self.review_list.topLevelItem(0))
        self.review_list.setVisible(bool(items))
        self.empty_label.setVisible(not items)
        if not summary:
            message = "Import a PDF from File to start reviewing questions."
        elif not summary.question_sets:
            message = "Finish setting up a question set in Tools → Needs setup."
        elif not summary.counts.total:
            message = "Add questions to a sheet or paper to start reviewing."
        elif selected_filter == ReviewFilter.REATTEMPT:
            message = "No questions need another attempt in this selection."
        else:
            message = "No questions match these filters."
        self.empty_label.setText(message)
        self._selection_changed()

    def _selection_changed(self, *_):
        row = self.review_list.currentItem()
        self.tracker_button.setEnabled(row is not None)
        self.marking_button.setEnabled(row is not None)
        self.notes.clear()
        self.selected_date.setText(row.text(4) if row else "")
        self.selected_date.setToolTip(f"Latest attempt   {row.text(4)}" if row else "")
        if row:
            item = row.data(0, Qt.ItemDataRole.UserRole)
            lines = []
            if item.question.note:
                lines.append(f"Question   {item.question.note}")
            if item.latest and item.latest.note:
                lines.append(f"Latest attempt   {item.latest.note}")
            self.notes.setPlainText("\n".join(lines))

    def _open(self, callback):
        row = self.review_list.currentItem()
        if row is not None:
            callback(row.data(0, Qt.ItemDataRole.UserRole), self.destination_args())
