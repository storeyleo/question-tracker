"""Home-only module drag/drop; payloads identify modules, never file paths."""
import json

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import QApplication, QFrame, QWidget

from question_tracker.domain.library import LibraryModule
from question_tracker.ui.shell import NameButton

MODULE_MIME = "application/x-question-tracker-module"


def module_mime(module: LibraryModule) -> QMimeData:
    mime = QMimeData()
    mime.setData(MODULE_MIME, json.dumps([module.year_name, module.module_name]).encode("utf-8"))
    return mime


def read_module(mime: QMimeData) -> LibraryModule | None:
    try:
        data = json.loads(bytes(mime.data(MODULE_MIME)))
        if isinstance(data, list) and len(data) == 2 and all(isinstance(part, str) for part in data):
            return LibraryModule(*data)
    except (ValueError, UnicodeError):
        pass
    return None


class ModuleDropArea(QWidget):
    module_dropped = Signal(object, object, object)

    def __init__(self, year: str, group_id: str | None, parent=None):
        super().__init__(parent)
        self.year = year
        self.year_target = False
        self.group_id = group_id
        self.setAcceptDrops(True)
        self.indicator = QFrame(self)
        self.indicator.setStyleSheet("background: palette(text);")
        self.indicator.hide()
        self.setProperty("moduleGroupId", group_id or "")
        self.setProperty("yearName", year)

    def accepts(self, mime):
        module = read_module(mime)
        return bool(module and self.year and module.year_name)

    def dragEnterEvent(self, event):
        if self.accepts(event.mimeData()):
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        self.dragEnterEvent(event)
        if event.isAccepted():
            self._position(event)

    def _position(self, event):
        rows = [row for row in self.findChildren(ModuleRow) if row.isVisibleTo(self)]
        rows.sort(key=lambda row: row.mapTo(self, row.rect().center()).y())
        before = next((row for row in rows if event.position().y() <
                       row.mapTo(self, row.rect().center()).y()), None)
        y = (before.mapTo(self, before.rect().topLeft()).y() if before else self.height() - 2)
        self.indicator.setGeometry(0, y, self.width(), 2)
        self.indicator.raise_()
        self.indicator.show()
        return before.module if before else None

    def dragLeaveEvent(self, event):
        self.indicator.hide()
        event.accept()

    def dropEvent(self, event):
        if not self.accepts(event.mimeData()):
            event.ignore()
            return
        event.setDropAction(Qt.DropAction.MoveAction)
        event.accept()
        before = self._position(event)
        self.indicator.hide()
        self.module_dropped.emit(read_module(event.mimeData()), self, before)


class ModuleRow(NameButton):
    """Drag the row itself without activating the module on release."""
    def __init__(self, module: LibraryModule, parent=None):
        super().__init__(module.module_name, parent)
        self.module = module
        self._press = None
        self.setObjectName("moduleRow")
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            if (event.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
                self._press = None
                self.setDown(False)
                drag = QDrag(self)
                drag.setPixmap(self.grab())
                drag.setMimeData(module_mime(self.module))
                drag.exec(Qt.DropAction.MoveAction)
                return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._press = None
        super().mouseReleaseEvent(event)
