"""Bookmark menu and type management."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QColorDialog, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QListWidget, QMessageBox, QPushButton, QVBoxLayout, QMenu, QToolButton

from question_tracker.application.tracking_service import TrackingError
from question_tracker.ui.dialogs import dialog_layout, divider, hint
from question_tracker.ui.tracker_commands import SetBookmarkColourCommand, SetBookmarkCommand, push_group


def ribbon_pixmap(types, size=16, max_width=None):
    """Overlap up to three ribbons, with the first assigned type in front."""
    visible = types[:3]
    width = max(1, round(size * 0.72))
    step = round(size * 0.35)
    if max_width is not None and len(visible) > 1:
        step = min(step, max(0, max_width - width) // (len(visible) - 1))
    total = width + step * (len(visible) - 1)
    pixmap = QPixmap(total * 2, size * 2)
    pixmap.setDevicePixelRatio(2)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    for index in reversed(range(len(visible))):
        x = total - width - index * step
        shape = QPolygonF([
            QPointF(x + 0.75, 0.75), QPointF(x + width - 0.75, 0.75),
            QPointF(x + width - 0.75, size - 1), QPointF(x + width / 2, size * 0.69),
            QPointF(x + 0.75, size - 1),
        ])
        painter.setBrush(QColor(visible[index].colour))
        for colour, thickness in (("#FFFFFF", 1.5), ("#263244", 0.55)):
            pen = QPen(QColor(colour), thickness)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.drawPolygon(shape)
    painter.end()
    return pixmap


def bookmark_icon(item):
    return QIcon(ribbon_pixmap((item,)))


def _ids(selection):
    return (selection,) if isinstance(selection, str) else selection


def _membership(service, selection):
    return {key: {item.id for item in service.get_question_bookmarks(key)}
            for key in _ids(selection)}


def _apply(service, stack, membership, type_id, checked):
    commands = [SetBookmarkCommand(service, key, not checked, checked, bookmark_type_id=type_id)
                for key, active in membership.items() if (type_id in active) != checked]
    push_group(stack, "Change question bookmarks", commands)


def toggle_default_bookmark(service, stack, question_id, parent):
    types = service.list_bookmark_types()
    if not types:
        BookmarkTypesDialog(service, stack, parent).exec()
        return
    type_id = types[0].id
    membership = _membership(service, question_id)
    checked = not all(type_id in active for active in membership.values())
    _apply(service, stack, membership, type_id, checked)


def build_bookmark_menu(button, service, stack, question_id, menu=None, after_manage=None):
    """Build the real actions independently of native popup presentation."""
    menu = menu if menu is not None else QMenu(button)
    menu.clear()
    membership = _membership(service, question_id)
    for item in service.list_bookmark_types():
        action = menu.addAction(bookmark_icon(item), item.name)
        action.setCheckable(True)
        action.setChecked(all(item.id in active for active in membership.values()))
        action.triggered.connect(lambda checked, item=item: _apply(
            service, stack, membership, item.id, checked
        ))
    menu.addSeparator()
    manage = menu.addAction("Manage bookmark types…")
    def manage_types():
        BookmarkTypesDialog(service, stack, button).exec()
        if after_manage is not None:
            after_manage()
    manage.triggered.connect(manage_types)
    return menu


class BookmarkButton(QToolButton):
    def __init__(self):
        super().__init__()
        self._compact = False
        self._label = "☆ Bookmark"
        self.setText(self._label)
        self.setAccessibleName(self._label)
        self.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
        self._state = None

    def set_compact(self, compact):
        self._compact = compact
        text = self._label[0] if compact else self._label
        if self.text() != text:
            self.setText(text)

    def refresh_state(self):
        if self._state is None:
            return
        service, selected_question = self._state
        question_id = selected_question()
        types = service.list_bookmark_types()
        membership = _membership(service, question_id) if question_id else {}
        active = [item for item in types if membership and
                  all(item.id in ids for ids in membership.values())]
        default = types[0] if types else None
        default_on = default is not None and default.id in {t.id for t in active}
        self._label = "★ Bookmarked" if default_on else "★ Other bookmarks" if active else "☆ Bookmark"
        self.setAccessibleName(self._label)
        self.set_compact(self._compact)
        self.setToolTip(
            ("On all: " if len(membership) > 1 else "Active: ") + (", ".join(t.name for t in active) or "None") + "\n" +
            (f"Click to {'remove' if default_on else 'add'} {default.name}. " if default else "Click to create a bookmark type. ") +
            "Use the arrow to choose types."
        )


def install_bookmark_menu(button, service, stack, selected_question, refresh):
    button._state = service, selected_question
    menu = QMenu(button)
    button.setMenu(menu)

    def prepare():
        question_id = selected_question()
        if question_id is not None:
            build_bookmark_menu(button, service, stack, question_id, menu, refresh)

    menu.aboutToShow.connect(prepare)
    menu.aboutToHide.connect(button.refresh_state)
    button.refresh_state()


class BookmarkTypesDialog(QDialog):
    def __init__(self, service, stack, parent=None):
        super().__init__(parent)
        self.service, self.stack = service, stack
        self.setWindowTitle("Bookmark types")
        self.resize(490, 370)
        layout = dialog_layout(self, "Bookmark types",
            "The first type is the default for the bookmark button.")
        self.list = QListWidget()
        self.list.setAccessibleName("Bookmark types")
        self.list.itemDoubleClicked.connect(lambda _: self.rename())
        layout.addWidget(self.list, 1)
        self.default_hint = hint("")
        layout.addWidget(self.default_hint)
        layout.addWidget(divider())
        row = QHBoxLayout()
        self.create_button = QPushButton("Create…")
        self.rename_button = QPushButton("Rename…")
        self.colour_button = QPushButton("Colour\u2026")
        self.delete_button = QPushButton("Delete…")
        for button, handler in ((self.create_button, self.create), (self.rename_button, self.rename),
                                (self.colour_button, self.change_colour), (self.delete_button, self.delete)):
            button.clicked.connect(handler)
            button.setAutoDefault(False)
            row.addWidget(button)
        row.addStretch()
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        row.addWidget(close)
        layout.addLayout(row)
        self.list.currentRowChanged.connect(self._update_actions)
        self.reload()

    def _update_actions(self, row):
        self.rename_button.setEnabled(row >= 0)
        self.colour_button.setEnabled(row >= 0)
        self.delete_button.setEnabled(row >= 0)

    def reload(self, selected_id=None):
        self.types = self.service.list_bookmark_types()
        self.list.clear()
        self.list.addItems([item.name for item in self.types])
        for index, item in enumerate(self.types):
            self.list.item(index).setIcon(bookmark_icon(item))
            self.list.item(index).setToolTip(item.colour)
        if self.types:
            self.list.setCurrentRow(next((i for i, item in enumerate(self.types) if item.id == selected_id), 0))
        self.default_hint.setText(f"Default   ·   {self.types[0].name}" if self.types else "Create your first bookmark type.")
        self._update_actions(self.list.currentRow())

    def selected(self):
        index = self.list.currentRow()
        return self.types[index] if index >= 0 else None

    def run(self, operation, *, clears_history=False):
        try:
            result = operation()
        except TrackingError as error:
            QMessageBox.warning(self, "Bookmark types", str(error))
            return
        # Commands referencing a deleted type must not recreate it on redo.
        if clears_history:
            self.stack.clear()
        self.reload(result.id if result else None)

    def create(self):
        name, accepted = QInputDialog.getText(self, "Create bookmark type", "Name:")
        if accepted:
            self.run(lambda: self.service.create_bookmark_type(name))

    def rename(self):
        item = self.selected()
        if item is None:
            return
        name, accepted = QInputDialog.getText(self, "Rename bookmark type", "Name:", text=item.name)
        if accepted:
            self.run(lambda: self.service.rename_bookmark_type(item.id, name))

    def change_colour(self):
        item = self.selected()
        if item is None:
            return
        chosen = QColorDialog.getColor(QColor(item.colour), self, f"Choose colour for {item.name}")
        if not chosen.isValid() or chosen.name().upper() == item.colour:
            return
        self.stack.push(SetBookmarkColourCommand(self.service, item, chosen.name().upper()))
        self.reload(item.id)

    def delete(self):
        item = self.selected()
        if item is None:
            return
        if QMessageBox.question(
            self, "Delete bookmark type", f'Delete "{item.name}" and its assignments? '
            "Questions, attempts, notes and other bookmark types are kept. This clears Undo/Redo history.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Yes:
            self.run(lambda: self.service.delete_bookmark_type(item.id), clears_history=True)
