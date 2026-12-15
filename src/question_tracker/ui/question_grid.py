"""Preview a question hierarchy one markable leaf per grid row."""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableView

from question_tracker.domain.questions import DEFAULT_COUNTERS, next_root_labels


class QuestionDraft(QAbstractTableModel):
    """Each row holds a question number and optional part and subpart indices."""

    def __init__(self, parent):
        super().__init__(parent)
        self.labels = next_root_labels((), 100)
        self.parts = DEFAULT_COUNTERS[1].available(26)
        self.subparts = DEFAULT_COUNTERS[2].available(20)
        self.rows = []
        self.column = 0
        self.limit = ""

    def _length(self, rows):
        # Leave space to expand the final question even at the batch limit.
        remaining = len(self.labels) - (rows[-1][0] if rows else 0)
        return len(rows) + max(remaining, 1)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else self._length(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return ("Question", "Part", "Subpart")[section]

    def data(self, index, role):
        row, col = index.row(), index.column()
        palette = self.parent().palette()
        if role == Qt.ItemDataRole.TextAlignmentRole:
            return Qt.AlignmentFlag.AlignCenter
        if row >= len(self.rows):
            if role == Qt.ItemDataRole.ForegroundRole:
                return palette.color(QPalette.ColorRole.PlaceholderText)
            if role == Qt.ItemDataRole.DisplayRole and col == 0:
                first = self.rows[-1][0] if self.rows else 0
                offset = first + row - len(self.rows)
                return self.labels[offset] if offset < len(self.labels) else None
            return None
        path = self.rows[row]
        if not path[col]:
            return None
        if role == Qt.ItemDataRole.BackgroundRole:
            if row == len(self.rows) - 1 and col == self.column:
                return palette.text()
            colour = palette.text().color()
            colour.setAlpha(32)
            return colour
        if role == Qt.ItemDataRole.ForegroundRole and row == len(self.rows) - 1 and col == self.column:
            return palette.base()
        if role == Qt.ItemDataRole.DisplayRole:
            if row and self.rows[row - 1][:col + 1] == path[:col + 1]:
                return None
            if col == 0:
                return self.labels[path[0] - 1]
            if col == 1:
                return self.parts[path[1] - 1]
            return self.subparts[path[2] - 1]

    def point(self, row, column):
        # Moving down advances siblings at the current depth. Moving right
        # refines the leaf in place. Move left before advancing a parent.
        if not self.labels:
            self.limit = "No question counters left. Extend the list in Counters."
            return
        rows = self.rows[:row + 1]
        self.limit = ""
        # When a diagonal move crosses a row and a column together, first
        # extend the previous level, then open a child on the destination.
        depth = min(column, self.column) if rows else 0
        while len(rows) <= row:
            root, part, sub = rows[-1] if rows else (0, 0, 0)
            if depth == 0:
                root, part, sub = root + 1, 0, 0
            elif depth == 1:
                root, part, sub = root or 1, part + 1, 0
            else:
                root, part, sub = root or 1, part or 1, sub + 1
            if root > len(self.labels) or part > len(self.parts) or sub > len(self.subparts):
                self.limit = ("100 questions per batch" if root > 100 else
                              "26 parts per question" if part > 26 else
                              "20 subparts per part" if sub > 20 else
                              "Custom list exhausted. Add more entries in Counters.")
                break
            rows.append((root, part, sub))
        root, part, sub = rows[-1]
        rows[-1] = root, part or int(column >= 1), sub or int(column == 2)
        self._update(rows, column)

    def _update(self, rows, column):
        old_count = self.rowCount()
        new_count = self._length(rows)
        if old_count < new_count:
            self.beginInsertRows(QModelIndex(), old_count, new_count - 1)
        elif old_count > new_count:
            self.beginRemoveRows(QModelIndex(), new_count, old_count - 1)
        self.rows, self.column = rows, column
        if old_count < new_count:
            self.endInsertRows()
        elif old_count > new_count:
            self.endRemoveRows()
        self.dataChanged.emit(self.index(0, 0), self.index(new_count - 1, 2))

    def clear(self):
        self.limit = ""
        self._update([], 0)

    def counts(self):
        result = []
        for root, part, sub in self.rows:
            if root > len(result):
                result.append([])
            if part > len(result[-1]):
                result[-1].append(0)
            if part:
                result[-1][part - 1] = sub
        return tuple(tuple(parts) for parts in result)


class QuestionGrid(QTableView):
    requested = Signal(object)
    status = Signal(str)
    guidance = "Move down or right, then click to add."

    def __init__(self):
        super().__init__()
        self.setObjectName("questionGrid")
        self.setAccessibleName("Build questions")
        self.setAccessibleDescription(self.guidance)
        self.draft = QuestionDraft(self)
        self.setModel(self.draft)
        self.setMouseTracking(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.horizontalHeader().setSectionsClickable(False)
        self.verticalHeader().hide()
        self.verticalHeader().setDefaultSectionSize(max(24, self.fontMetrics().height() + 6))
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pressed_inside = False
        self.edge_scroll = QTimer(self)
        self.edge_scroll.setInterval(170)
        self.edge_scroll.timeout.connect(self._scroll_drag)

    def _scroll_drag(self):
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + self.direction)
        self.preview(self.indexAt(self.drag_point))
        if self.draft.limit:
            self.edge_scroll.stop()

    def reset_questions(self, questions, counters=DEFAULT_COUNTERS):
        self.clear()
        self.draft.beginResetModel()
        self.draft.labels = next_root_labels(questions, 100, counters[0])
        self.draft.parts = counters[1].available(26)
        self.draft.subparts = counters[2].available(20)
        self.draft.endResetModel()
        self.status.emit(self._guidance())
        self.scrollToTop()

    def clear(self):
        self.edge_scroll.stop()
        self.pressed_inside = False
        self.draft.clear()
        self.status.emit(self._guidance())

    def _guidance(self):
        return self.guidance if self.draft.labels else "No question counters left. Extend the list in Counters."

    def preview(self, index):
        if not index.isValid():
            return
        self.draft.point(index.row(), index.column())
        count = len(self.draft.rows)
        self.status.emit(self.draft.limit or
                         f"{count} markable question{'s' if count != 1 else ''} · Click to add")

    def commit(self):
        if self.draft.rows and not self.draft.limit:
            counts = self.draft.counts()
            self.clear()
            self.requested.emit(counts)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        self.preview(self.indexAt(point))
        if self.pressed_inside:
            self.drag_point = point
            self.direction = -1 if point.y() < 10 else 1 if point.y() >= self.viewport().height() - 10 else 0
            if not self.direction:
                self.edge_scroll.stop()
            elif not self.edge_scroll.isActive():
                self.edge_scroll.start()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.pressed_inside = True
            self.preview(self.indexAt(event.position().toPoint()))

    def mouseReleaseEvent(self, event):
        if self.pressed_inside and event.button() == Qt.MouseButton.LeftButton:
            self.edge_scroll.stop()
            self.pressed_inside = False
            index = self.indexAt(event.position().toPoint())
            if index.isValid():
                self.preview(index)
                self.commit()
            else:
                self.clear()

    def wheelEvent(self, event):
        super().wheelEvent(event)
        self.preview(self.indexAt(event.position().toPoint()))

    def hideEvent(self, event):
        self.clear()
        super().hideEvent(event)

    def leaveEvent(self, event):
        self.clear()
        super().leaveEvent(event)

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape and self.draft.rows:
            self.clear()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.commit()
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Left, Qt.Key.Key_Right):
            row = len(self.draft.rows) - 1
            col = self.draft.column
            row += (key == Qt.Key.Key_Down) - (key == Qt.Key.Key_Up)
            col += (key == Qt.Key.Key_Right) - (key == Qt.Key.Key_Left)
            index = self.draft.index(max(0, min(row, self.draft.rowCount() - 1)), max(0, min(col, 2)))
            self.preview(index)
            self.scrollTo(index)
        else:
            super().keyPressEvent(event)
