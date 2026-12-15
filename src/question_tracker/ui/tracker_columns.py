"""Pinned, independently scrolling columns for a module tracker."""
from math import sqrt

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QInputDialog, QMenu, QMessageBox,
    QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from question_tracker.ui.shell import NameLabel


DIVIDER_WIDTH = 9


class TabHeading(NameLabel):
    def __init__(self, board, tab):
        super().__init__()
        self.board = board
        self.key = tab.id
        self.origin = None
        self.setObjectName("trackerCategory")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setStyleSheet("font-size: 15px; font-weight: 600;")
        self.set_name(tab.name)
        self.setToolTip(f"{tab.name} · Drag to reorder")
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.globalPosition().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self.origin is None:
            return
        outer = self.board.screen.tracker_scroll
        x = outer.viewport().mapFromGlobal(event.globalPosition().toPoint()).x()
        bar = outer.horizontalScrollBar()
        if x < 24 or x > outer.viewport().width() - 24:
            bar.setValue(bar.value() + (-24 if x < 24 else 24))

    def mouseReleaseEvent(self, event):
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        origin, self.origin = self.origin, None
        point = event.globalPosition().toPoint()
        if origin is None or abs(point.x() - origin.x()) < QApplication.startDragDistance():
            return
        x = self.board.mapFromGlobal(point).x()
        columns = self.board.columns.values()
        index = sum(c.geometry().right() < x for c in columns)
        self.board.move(self.key, min(index, len(columns) - 1))


class Divider(QWidget):
    def __init__(self, board, key):
        super().__init__()
        self.board = board
        self.key = key
        self.origin = None
        self.setFixedWidth(DIVIDER_WIDTH)
        self.setCursor(Qt.CursorShape.SplitHCursor)
        self.setToolTip("Drag to change the number of boxes per row")
        line = QFrame()
        line.setStyleSheet("background: palette(mid);")
        line.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 0)
        layout.addWidget(line)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.origin = event.globalPosition().x()
            self.initial = self.board.counts[self.key]

    def mouseMoveEvent(self, event):
        if self.origin is not None:
            steps = round((event.globalPosition().x() - self.origin) / self.board.pitch)
            if steps:
                self.board.begin_manual_resize()
            if not self.board.screen.autofit_button.isChecked():
                self.board.reflow(self.key, self.initial + steps)

    def mouseReleaseEvent(self, event):
        if self.origin is not None:
            self.mouseMoveEvent(event)
            self.origin = None
            count = self.board.counts[self.key]
            if self.initial != count:
                self.board.model.resize(self.key, count)


class TrackerColumns(QWidget):
    def __init__(self, screen, snapshot, pitch, margin):
        super().__init__()
        self.screen = screen
        self.model = screen.tab_layout
        self.pitch = pitch
        self.margin = margin
        self.columns = {}
        self.scrolls = {}
        self.counts = {}
        self.minimums = {}
        self.weights = {}
        self.syncing = False
        self.sheets = {tab.id: [] for tab in self.model.tabs}
        for sheet in snapshot.question_sets:
            self.sheets[self.model.target(sheet.question_set)].append(sheet)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        for index, tab in enumerate(self.model.tabs):
            key = tab.id
            column = self.columns[key] = QWidget()
            layout.addWidget(column)
            stack = QVBoxLayout(column)
            stack.setContentsMargins(0, 0, 0, 0)
            stack.setSpacing(0)
            header = QHBoxLayout()
            header.setContentsMargins(margin, 2, 4, 2)
            header.addWidget(TabHeading(self, tab), 1)
            header.addWidget(self.options(index, tab))
            stack.addLayout(header)
            area = self.scrolls[key] = QScrollArea()
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            area.setWidgetResizable(True)
            area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            stack.addWidget(area, 1)
            layout.addWidget(Divider(self, key))
            # A root may span rows, but a group of grandchildren never does.
            self.minimums[key] = max((span.end_column - span.start_column + 1
                                      for sheet in self.sheets[key] for span in sheet.parent_spans
                                      if span.depth == 1), default=1)
            lengths = [len(sheet.columns) for sheet in self.sheets[key]]
            # Reward both long sheets and a large overall workload, without
            # letting one very long paper take all the available space.
            self.weights[key] = sqrt(sum(lengths)) + sqrt(max(lengths, default=0))
            area.verticalScrollBar().valueChanged.connect(lambda _, k=key: self.sync(k))
        layout.addStretch()
        self.apply_widths()

    def overhead(self, key):
        return 2 * self.margin + self.scrolls[key].verticalScrollBar().sizeHint().width()

    def apply_widths(self):
        if not self.screen.autofit_button.isChecked():
            for tab in self.model.tabs:
                self.reflow(tab.id, tab.boxes)
            return
        available = self.screen.tracker_scroll.viewport().width() - DIVIDER_WIDTH * len(self.columns)
        minima = {key: max(160, self.overhead(key) + minimum * self.pitch)
                  for key, minimum in self.minimums.items()}
        extra = max(0, available - sum(minima.values()))
        weights = self.weights if any(self.weights.values()) else dict.fromkeys(minima, 1)
        total = sum(weights.values())
        allocated = 0
        cumulative = 0
        for key, minimum in minima.items():
            cumulative += weights[key]
            share = round(extra * cumulative / total)
            width = minimum + share - allocated
            allocated = share
            self.reflow(key, (width - self.overhead(key)) // self.pitch, width)

    def begin_manual_resize(self):
        if self.screen.autofit_button.isChecked():
            # Keep the active handle alive and start from the fitted widths.
            self.model.save_widths(self.counts)
            self.screen.autofit_button.setChecked(False)

    def reflow(self, key, boxes, width=None):
        boxes = max(self.minimums[key], boxes)
        self.columns[key].setFixedWidth(width or max(160, boxes * self.pitch + self.overhead(key)))
        if self.counts.get(key) == boxes:
            return
        self.counts[key] = boxes
        area = self.scrolls[key]
        bar = area.verticalScrollBar()
        position = bar.value()
        # Keep the other columns stationary while the scrollbar range changes.
        self.syncing = True
        old = area.takeWidget()
        if old is not None:
            old.hide()
            old.deleteLater()
            for sheet in self.sheets[key]:
                for span in sheet.hierarchy_headings:
                    self.screen.hierarchy_headings.pop(span.question.id, None)
        content = self.screen._sheet_grid(self.sheets[key], boxes, board=self)
        area.setWidget(content)
        bar.setValue(position)
        self.syncing = False
        for question_id in self.screen.selection.ids:
            selected = self.screen.question_cells.get(question_id)
            if selected and area.isAncestorOf(selected):
                selected.set_selected(True)

    def sync(self, key):
        source = self.scrolls[key].verticalScrollBar()
        if self.syncing or not self.screen.sync_columns or not source.maximum():
            return
        self.syncing = True
        try:
            fraction = source.value() / source.maximum()
            for area in self.scrolls.values():
                bar = area.verticalScrollBar()
                if bar != source:
                    bar.setValue(round(bar.maximum() * fraction))
        finally:
            self.syncing = False

    def jump(self, key):
        self.screen.tracker_scroll.horizontalScrollBar().setValue(self.columns[key].x())

    def refresh(self, key):
        self.screen.refresh_current()
        board = self.screen.column_board
        QTimer.singleShot(0, board, lambda: board.jump(key))

    def move(self, key, index):
        if self.model.tabs[index].id != key:
            self.model.move(key, index)
            self.refresh(key)

    def name_tab(self, tab=None):
        name, ok = QInputDialog.getText(self, "Rename tab" if tab else "New tab",
                                        "Tab name", text=tab.name if tab else "")
        if ok:
            try:
                key = self.model.name_tab(name, tab.id if tab else None)
            except ValueError as error:
                QMessageBox.warning(self, "Tab name", str(error))
                return
            self.refresh(key)

    def remove(self, tab):
        destinations = {t.name: t.id for t in self.model.tabs if t.id != tab.id}
        name, ok = QInputDialog.getItem(self, "Remove tab", f"Move all sheets from {tab.name} to",
                                        list(destinations), 0, False)
        if ok:
            self.model.remove(tab.id, destinations[name])
            self.refresh(destinations[name])

    def options(self, index, tab):
        button = QToolButton()
        button.setText("⋯")
        button.setAccessibleName(f"Options for {tab.name}")
        button.setAutoRaise(True)
        button.setStyleSheet("QToolButton::menu-indicator { image: none; }")
        button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(button)
        button.setMenu(menu)
        menu.addAction("Rename tab…", lambda: self.name_tab(tab))
        left = menu.addAction("Move left", lambda: self.move(tab.id, index - 1))
        left.setEnabled(index > 0)
        right = menu.addAction("Move right", lambda: self.move(tab.id, index + 1))
        right.setEnabled(index + 1 < len(self.model.tabs))
        menu.addAction("Reset width to 15 boxes", lambda: self.reset_width(tab.id))
        menu.addSeparator()
        remove = menu.addAction("Remove tab…", lambda: self.remove(tab))
        remove.setEnabled(len(self.model.tabs) > 1)
        return button

    def reset_width(self, key):
        self.begin_manual_resize()
        self.model.resize(key, 15)
        self.reflow(key, 15)

    def sheet_menu(self, title, sheet):
        menu = QMenu(title)
        menu.addSection("Move to tab")
        for tab in self.model.tabs:
            action = menu.addAction(tab.name.replace("&", "&&"))
            action.setEnabled(tab.id != self.model.target(sheet))
            action.triggered.connect(lambda _, k=tab.id: self.assign(sheet.id, k))
        title.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        title.customContextMenuRequested.connect(lambda pos: menu.popup(title.mapToGlobal(pos)))

    def assign(self, sheet_id, key):
        self.model.assign(sheet_id, key)
        self.refresh(key)

    def populate(self, menu):
        menu.clear()
        menu.addAction("New tab…", lambda: self.name_tab())
        sync = menu.addAction("Sync scrolling")
        sync.setCheckable(True)
        sync.setChecked(self.screen.sync_columns)
        sync.toggled.connect(self.toggle_sync)
        menu.addSection("Go to tab")
        for tab in self.model.tabs:
            action = menu.addAction(tab.name.replace("&", "&&"))
            action.triggered.connect(lambda _, k=tab.id: self.jump(k))

    def toggle_sync(self, enabled):
        self.screen.sync_columns = enabled
        if enabled and self.screen.snapshot:
            self.sync(self.model.target(self.screen.snapshot.question_set))
