"""Adjustable Review columns and compact, read-only question details."""
from html import escape

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QPalette, QTextDocument, QAbstractTextDocumentLayout
from PySide6.QtWidgets import (
    QHeaderView, QMenu, QStyle, QStyledItemDelegate, QStyleOptionViewItem,
    QToolTip, QTreeWidget,
)

from question_tracker.ui import preferences
from question_tracker.ui.notes import MATH, render_note
from question_tracker.ui.tracker import ATTEMPT_STYLES


class ReviewTable(QTreeWidget):
    """Keep explicit user widths, sharing the remaining space among untouched columns."""

    def __init__(self, name, key, headings, widths):
        super().__init__()
        self.setObjectName("reviewTable")
        self.setAccessibleName(name)
        self.setRootIsDecorated(False)
        self.setUniformRowHeights(True)
        self.setHorizontalScrollMode(QTreeWidget.ScrollMode.ScrollPerPixel)
        self.setHeaderLabels(headings)
        self.defaults = widths
        self.settings = preferences.default_settings()
        self.key = f"ui/v1/review/{key}"
        self._adjusting = True
        self.widths = {}
        header = self.header()
        header.setStretchLastSection(False)
        header.setMinimumSectionSize(48)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setSectionsMovable(True)
        header.setFirstSectionMovable(True)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._menu)
        for i, title in enumerate(headings):
            self.headerItem().setToolTip(i, f"{title}\nDrag to move, drag an edge to resize or right-click to reset.")
            value = self.settings.value(f"{self.key}/width/{i}")
            try:
                if value is not None and 48 <= int(value) <= 10000:
                    self.widths[i] = int(value)
            except (ValueError, TypeError, OverflowError):
                pass
        order = str(self.settings.value(f"{self.key}/order", "")).split(",")
        if sorted(order) == [str(i) for i in range(len(widths))]:
            self._reorder(map(int, order))
        self._adjusting = False
        header.sectionMoved.connect(self._save_order)
        header.sectionResized.connect(self._save_width)
        self.fit_columns()

    def _reorder(self, order):
        header = self.header()
        for visual, logical in enumerate(order):
            header.moveSection(header.visualIndex(logical), visual)

    def _save_order(self, *_):
        if not self._adjusting:
            order = [str(self.header().logicalIndex(i)) for i in range(self.columnCount())]
            self.settings.setValue(f"{self.key}/order", ",".join(order))

    def _save_width(self, logical, old, width):
        if not self._adjusting and width >= 48 and not self.isColumnHidden(logical):
            self.widths[logical] = width
            self.settings.setValue(f"{self.key}/width/{logical}", width)

    def _menu(self, point):
        menu = QMenu()
        reset = menu.addAction("Reset column widths and order")
        if menu.exec(self.header().mapToGlobal(point)) == reset:
            self.reset_columns()

    def reset_columns(self):
        self._adjusting = True
        self.settings.remove(self.key)
        self.widths.clear()
        self._reorder(range(self.columnCount()))
        self._adjusting = False
        self.fit_columns()

    def set_compact_column(self, logical, hidden):
        if self.isColumnHidden(logical) != hidden:
            self._adjusting = True
            self.setColumnHidden(logical, hidden)
            self._adjusting = False
            self.fit_columns()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_columns()

    def fit_columns(self):
        if self._adjusting:
            return
        self._adjusting = True
        try:
            visible = [i for i in range(self.columnCount()) if not self.isColumnHidden(i)]
            free = [i for i in visible if i not in self.widths]
            remaining = self.viewport().width() - sum(self.widths.get(i, 0) for i in visible)
            # Divide proportionally below the preferred width. On wider windows
            # give extra space to sheet names and question notes.
            preferred = sum(self.defaults[i] for i in free)
            expandable = [i for i in free if i in (0, 5)] or free
            sizes = dict(self.widths)
            if remaining >= preferred:
                extra = remaining - preferred
                for i in free:
                    sizes[i] = self.defaults[i]
                for n, i in enumerate(expandable):
                    share = extra // (len(expandable) - n)
                    sizes[i] += share
                    extra -= share
            else:
                spare = max(0, remaining - 48 * len(free))
                weight = preferred - 48 * len(free)
                for i in free:
                    share = round(spare * (self.defaults[i] - 48) / weight)
                    sizes[i] = 48 + share
                    spare -= share
                    weight -= self.defaults[i] - 48
            for i in visible:
                self.setColumnWidth(i, sizes[i])
        finally:
            self._adjusting = False


def _background(delegate, painter, option, index):
    style = QStyleOptionViewItem(option)
    delegate.initStyleOption(style, index)
    style.text = ""
    style.widget.style().drawControl(QStyle.ControlElement.CE_ItemViewItem, style, painter, style.widget)
    role = (QPalette.ColorRole.HighlightedText if style.state & QStyle.StateFlag.State_Selected
            else QPalette.ColorRole.Text)
    return style.palette.color(role)


class ResultsDelegate(QStyledItemDelegate):
    """Latest result at left, then progressively older strokes."""

    @staticmethod
    def markers(rect, count, metrics):
        size = min(14, max(4, rect.height() - 4))
        left = rect.left() + 8
        top = rect.top() + (rect.height() - size) // 2
        yield QRect(left, top, size, size)
        x = left + size + 5
        available = rect.right() - x - 4
        if (count - 1) * 7 > available:
            available -= metrics.horizontalAdvance(f"+{count}") + 4
        for i in range(min(count - 1, max(0, available // 7))):
            yield QRect(x + i * 7, top, 4, size)

    def paint(self, painter, option, index):
        item = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if not item or not item.attempts:
            super().paint(painter, option, index)
            return
        painter.save()
        painter.setClipRect(option.rect)
        ink = _background(self, painter, option, index)
        count = len(item.attempts)
        markers = list(self.markers(option.rect, count, option.fontMetrics))
        for rect, attempt in zip(markers, item.attempts):
            painter.fillRect(rect, QColor(ATTEMPT_STYLES[attempt.status].colour))
        if count > len(markers):
            painter.setPen(ink)
            area = QRect(option.rect)
            area.setLeft(markers[-1].right() + 5)
            painter.drawText(area, Qt.AlignmentFlag.AlignVCenter, f"+{count - len(markers)}")
        painter.restore()

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        item = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if item and item.attempts:
            return QSize(32 + 7 * (len(item.attempts) - 1), max(20, size.height()))
        return size

    def helpEvent(self, event, view, option, index):
        item = index.siblingAtColumn(0).data(Qt.ItemDataRole.UserRole)
        if not item or not item.attempts:
            return super().helpEvent(event, view, option, index)
        for n, rect in enumerate(self.markers(option.rect, len(item.attempts), option.fontMetrics)):
            if rect.adjusted(-1, -2, 2, 2).contains(event.pos()):
                attempt = item.attempts[n]
                label = "Latest" if n == 0 else f"Attempt {len(item.attempts) - n}"
                text = f"{label} ? {ATTEMPT_STYLES[attempt.status].label}\n{attempt.timestamp.astimezone():%d %b %Y  %H:%M}"
                if attempt.note:
                    text += "\n" + attempt.note
                QToolTip.showText(event.globalPos(), "<qt>" + escape(text).replace("\n", "<br>") + "</qt>",
                                  view.viewport(), rect)
                return True
        return super().helpEvent(event, view, option, index)


class QuestionNoteDelegate(QStyledItemDelegate):
    """Show inline math without creating a text editor for every row."""

    def paint(self, painter, option, index):
        text = index.data()
        if not text or not MATH.search(text):
            super().paint(painter, option, index)
            return
        painter.save()
        ink = _background(self, painter, option, index)
        doc = QTextDocument()
        doc.setDefaultFont(option.font)
        doc.setDocumentMargin(0)
        render_note(doc, text, ink, single_line=True)
        rect = option.rect.adjusted(7, 0, -6, 0)
        painter.setPen(ink)
        if doc.idealWidth() > rect.width():
            painter.drawText(rect, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "\u2026")
            rect.adjust(0, 0, -option.fontMetrics.horizontalAdvance("\u2026"), 0)
        painter.setClipRect(rect)
        painter.translate(rect.left(), rect.top() + (rect.height() - doc.size().height()) / 2)
        context = QAbstractTextDocumentLayout.PaintContext()
        context.palette.setColor(QPalette.ColorRole.Text, ink)
        doc.documentLayout().draw(painter, context)
        painter.restore()
