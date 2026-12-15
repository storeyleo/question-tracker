"""Rotate a single viewer's pages without writing to the managed PDF."""

from __future__ import annotations

from io import BytesIO
from typing import TYPE_CHECKING

from PySide6.QtCore import QBuffer, QIODevice, QObject
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QMessageBox

if TYPE_CHECKING:
    from question_tracker.ui.pdf_pane import PdfPane


def _rotated_copy(source: bytes, degrees: int) -> bytes:
    if not degrees:
        return source
    from pypdf import PdfWriter

    writer = PdfWriter(clone_from=BytesIO(source))
    for page in writer.pages:
        page.rotate(degrees)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


class PdfRotation(QObject):
    def __init__(self, pane: PdfPane) -> None:
        super().__init__(pane)
        self._buffer: QBuffer | None = None
        self.degrees = 0

    def reset(self) -> None:
        # QPdfDocument reads the buffer on demand, even after load() returns.
        # Only release it once the document is closed.
        if self._buffer is not None:
            self._buffer.close()
            self._buffer.deleteLater()
            self._buffer = None
        self.degrees = 0

    def rotate_clockwise(self) -> None:
        pane: PdfPane = self.parent()
        doc = pane.document
        if not pane.current_file_id or doc.status() != QPdfDocument.Status.Ready:
            return

        degrees = (self.degrees + 90) % 360
        try:
            path = pane.library_service.path_for_file(pane.current_file_id)
            buffer = QBuffer()
            buffer.setData(_rotated_copy(path.read_bytes(), degrees))
            buffer.open(QIODevice.OpenModeFlag.ReadOnly)
            # Ensure Qt accepts the entire copy before releasing the current view.
            preview = QPdfDocument()
            preview.load(buffer)
            if preview.status() != QPdfDocument.Status.Ready or preview.pageCount() != doc.pageCount():
                raise ValueError("Unable to render the rotated document.")
            preview.close()
            buffer.seek(0)
        except Exception as error:
            # A PDF can be readable by Qt even when pypdf cannot rewrite it.
            QMessageBox.warning(pane, "Rotate PDF", f"Could not rotate this PDF.\n{error}")
            return

        page_number = pane.current_page + 1
        pane._release_document()
        self.degrees = degrees
        self._buffer = buffer
        buffer.setParent(doc)
        doc.load(buffer)
        pane.jump_to_page(page_number)
        pane.search_model.setSearchString(pane.search_edit.text())
