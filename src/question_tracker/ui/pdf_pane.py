from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QEvent, QObject, QPointF, Qt, Signal
from PySide6.QtPdf import QPdfDocument, QPdfSearchModel
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QMessageBox,
    QMenu,
    QToolButton,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from question_tracker.application.library_service import LibraryError, LibraryService
from question_tracker.domain.library import (
    DocumentType,
    FileAvailability,
    FileRole,
    LibraryModule,
    ManagedFile,
    STANDARD_CATEGORY_FOLDERS,
)
from question_tracker.ui.layout_spacing import CONTROL_SPACING, compact_layout
from question_tracker.ui.file_recovery import confirm_pdf_replacement
from question_tracker.ui.pdf_rotation import PdfRotation
from question_tracker.domain.tracking import SetupState


PDF_ERROR_MESSAGES = {
    QPdfDocument.Error.Unknown: "The PDF could not be opened.",
    QPdfDocument.Error.DataNotYetAvailable: "The PDF data is not available yet.",
    QPdfDocument.Error.FileNotFound: "The PDF file could not be found.",
    QPdfDocument.Error.InvalidFileFormat: "The file is not a valid readable PDF.",
    QPdfDocument.Error.IncorrectPassword: "The PDF is password-protected or the password is incorrect.",
    QPdfDocument.Error.UnsupportedSecurityScheme: "The PDF uses an unsupported security scheme.",
}


class ManagedPdfBrowser(QTreeWidget):
    """Small managed-library browser used independently by each PDF pane."""

    file_activated = Signal(str)
    FILE_ID_ROLE = int(Qt.ItemDataRole.UserRole)
    FOLDER_PATH_ROLE = FILE_ID_ROLE + 1

    def __init__(
        self, library_service: LibraryService, parent: QWidget | None = None,
        *, expanded_roots: set[tuple[str, ...]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self.expanded_roots = expanded_roots
        self._folder_items: dict[tuple[str, ...], QTreeWidgetItem] = {}
        self._file_items: dict[str, QTreeWidgetItem] = {}
        self._path_items: dict[tuple[str, ...], QTreeWidgetItem] = {}
        self.setColumnCount(2)
        self.setHeaderLabels(("Managed PDFs", "Status / actions"))
        self.setIndentation(14)
        self.header().setStretchLastSection(False)
        self.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.header().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.itemActivated.connect(self._activate_item)
        self.itemClicked.connect(self._item_clicked)
        if expanded_roots is not None:
            self.itemCollapsed.connect(self._remember_collapse)

    def _remember_collapse(self, item):
        path = _item_relative_path(item, self.FOLDER_PATH_ROLE)
        if path:
            # An explicit collapse overrides an earlier Expand all on an ancestor.
            for size in range(1, len(path) + 1):
                self.expanded_roots.discard(path[:size])

    def populate(
        self,
        *,
        focus_module: LibraryModule | None = None,
        highlighted_file_ids: Iterable[str] = (),
        years: Iterable[str] = (),
        modules: Iterable[LibraryModule] = (),
        folders: Iterable[PurePosixPath] = (),
    ) -> None:
        highlighted = set(highlighted_file_ids)
        expanded_paths = {
            path for path, item in self._folder_items.items() if item.isExpanded()
        }
        current_item = self.currentItem()
        selected_path = (
            None
            if current_item is None
            else _item_relative_path(current_item, self.FOLDER_PATH_ROLE)
        )
        self.clear()
        self._folder_items = {}
        self._file_items = {}
        self._path_items = {}

        def ensure_folder(parts: tuple[str, ...]) -> QTreeWidgetItem:
            existing = self._folder_items.get(parts)
            if existing is not None:
                return existing
            parent = ensure_folder(parts[:-1]) if len(parts) > 1 else None
            item = QTreeWidgetItem([parts[-1], "Expand all"])
            item.setData(0, self.FOLDER_PATH_ROLE, "/".join(parts))
            item.setToolTip(0, "/".join(parts))
            item.setToolTip(1, f"Expand everything under {parts[-1]}")
            self._folder_items[parts] = item
            self._path_items[parts] = item
            if parent is None:
                self.addTopLevelItem(item)
            else:
                parent.addChild(item)
            return item

        for year_name in sorted(set(years), key=str.casefold):
            ensure_folder((year_name,))
        for module in sorted(
            set(modules),
            key=lambda item: (
                item.year_name.casefold(),
                item.module_name.casefold(),
            ),
        ):
            ensure_folder((module.year_name, module.module_name))
            for category in STANDARD_CATEGORY_FOLDERS:
                ensure_folder((module.year_name, module.module_name, category))
        for folder in sorted(
            set(folders), key=lambda item: item.as_posix().casefold()
        ):
            if folder.parts:
                ensure_folder(folder.parts)

        for managed_file in sorted(
            self.library_service.list_files(),
            key=lambda item: item.relative_path.as_posix().casefold(),
        ):
            parts = managed_file.relative_path.parts
            if len(parts) < 4:
                continue
            parent = ensure_folder(parts[:-1])
            label = parts[-1]
            if managed_file.id in highlighted:
                label = f"Associated — {label}"
            if managed_file.availability is FileAvailability.MISSING:
                label = f"{label} [Missing]"
            file_item = QTreeWidgetItem([label])
            sets = self.library_service.question_sets_for_file(managed_file.id, FileRole.MAIN)
            state = (
                "Ready" if sets and sets[0].setup_state is SetupState.READY
                else "Needs Setup" if sets
                else "Solution / reference" if managed_file.document_type is DocumentType.SOLUTION
                else "Unconfigured"
            )
            file_item.setText(1, state)
            file_item.setData(0, self.FILE_ID_ROLE, managed_file.id)
            file_item.setData(
                0, self.FOLDER_PATH_ROLE, managed_file.relative_path.as_posix()
            )
            file_item.setToolTip(0, managed_file.relative_path.as_posix())
            parent.addChild(file_item)
            self._file_items[managed_file.id] = file_item
            self._path_items[parts] = file_item
            if managed_file.id in highlighted:
                highlighted_parent = parent
                while highlighted_parent is not None:
                    highlighted_parent.setExpanded(True)
                    highlighted_parent = highlighted_parent.parent()

        for path in tuple(self.expanded_roots or ()):
            item = self._folder_items.get(path)
            if item is not None:
                self.expand_descendants(item)

        for path in expanded_paths:
            item = self._folder_items.get(path)
            if item is not None:
                item.setExpanded(True)

        module_item = (
            None
            if focus_module is None
            else self._folder_items.get(
                (focus_module.year_name, focus_module.module_name)
            )
        )
        if module_item is not None:
            parent = module_item
            while parent is not None:
                parent.setExpanded(True)
                parent = parent.parent()
            for index in range(module_item.childCount()):
                module_item.child(index).setExpanded(True)

        selected_item = (
            None if selected_path is None else self._path_items.get(selected_path)
        )
        if selected_item is not None:
            self.setCurrentItem(selected_item)
        elif module_item is not None:
            self.setCurrentItem(module_item)

    def folder_item(self, parts: tuple[str, ...]) -> QTreeWidgetItem | None:
        return self._folder_items.get(parts)

    def file_item(self, file_id: str) -> QTreeWidgetItem | None:
        return self._file_items.get(file_id)

    def expand_descendants(self, item: QTreeWidgetItem) -> None:
        """Expand one folder branch without changing unrelated branches."""
        item.setExpanded(True)
        for index in range(item.childCount()):
            child = item.child(index)
            if child.childCount():
                self.expand_descendants(child)

    def selected_file_id(self) -> str | None:
        item = self.currentItem()
        if item is None:
            return None
        file_id = item.data(0, self.FILE_ID_ROLE)
        return str(file_id) if file_id is not None else None

    def _activate_item(self, item: QTreeWidgetItem, column: int) -> None:
        del column
        file_id = item.data(0, self.FILE_ID_ROLE)
        if file_id is not None:
            self.file_activated.emit(str(file_id))

    def _item_clicked(self, item: QTreeWidgetItem, column: int) -> None:
        if column == 1 and item.data(0, self.FILE_ID_ROLE) is None:
            path = _item_relative_path(item, self.FOLDER_PATH_ROLE)
            if path is not None and self.expanded_roots is not None:
                self.expanded_roots.add(path)
            self.expand_descendants(item)


def _item_relative_path(
    item: QTreeWidgetItem, path_role: int
) -> tuple[str, ...] | None:
    value = item.data(0, path_role)
    if not isinstance(value, str) or not value:
        return None
    return PurePosixPath(value).parts


class _DocumentView(QPdfView):
    """Keep the reading position when Qt rescales fitted pages during a resize."""

    def resizeEvent(self, event):
        bar = self.verticalScrollBar()
        height = bar.maximum() + bar.pageStep()
        position = bar.value()
        page = self.pageNavigator().currentPage()
        super().resizeEvent(event)
        if self.zoomMode() == QPdfView.ZoomMode.Custom or not height or not position:
            return
        # A fixed pixel offset points at a different page once the page width changes.
        new_height = bar.maximum() + bar.pageStep()
        if height != new_height:
            bar.setValue(round(position * new_height / height))
            if page != self.pageNavigator().currentPage() and 0 <= page < self.document().pageCount():
                self.pageNavigator().jump(page, QPointF())


class PdfPane(QWidget):
    """One independent managed-file browser and QPdfView document session."""

    file_opened = Signal(str)
    mode_changed = Signal(str)
    interaction_occurred = Signal()

    DEFAULT_ZOOM_FACTOR = 1.0
    MIN_ZOOM_FACTOR = 0.25
    MAX_ZOOM_FACTOR = 4.0
    ZOOM_STEP = 1.2

    def __init__(
        self,
        library_service: LibraryService,
        pane_name: str,
        parent: QWidget | None = None,
        *,
        preview: bool = False,
    ) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self.pane_name = pane_name
        self.preview = preview
        self.setObjectName(f"{pane_name}PdfPane")
        self.setMinimumWidth(0)
        self.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )
        self.current_file_id: str | None = None
        self.mode = "files"
        self._focus_module: LibraryModule | None = None
        self._highlighted_file_ids: tuple[str, ...] = ()
        self._updating_page = False
        self._releasing_document = False
        self._zoom_factor = self.DEFAULT_ZOOM_FACTOR
        self._comparison = preview
        self._manual_zoom = False

        self.document = QPdfDocument(self)
        self.search_model = QPdfSearchModel(self)
        self.search_model.setDocument(self.document)
        self.pdf_view = _DocumentView()
        self.pdf_view.setObjectName(f"{pane_name}PdfView")
        self.pdf_view.setDocument(self.document)
        self.pdf_view.setSearchModel(self.search_model)
        self.pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
        self.pdf_view.setMinimumWidth(0)

        self.rotation = PdfRotation(self)

        self.browser = ManagedPdfBrowser(library_service)
        self.browser.setAlternatingRowColors(True)
        self.browser.setFrameShape(QFrame.Shape.NoFrame)
        self.browser.setObjectName(f"{pane_name}PdfBrowser")
        self.browser.file_activated.connect(self.open_managed_file)
        self.browser.currentItemChanged.connect(self._browser_selection_changed)
        self.open_button = QPushButton("Open PDF")
        self.open_button.setObjectName(f"{pane_name}OpenPdfButton")
        self.open_button.setEnabled(False)
        self.open_button.clicked.connect(self.open_selected_file)
        browser_page = QWidget()
        browser_layout = QVBoxLayout(browser_page)
        browser_layout.setContentsMargins(0, 0, 0, 0)
        browser_hint = QLabel("Double-click a managed PDF, or select one and open it.")
        browser_hint.setWordWrap(True)
        browser_layout.addWidget(browser_hint)
        browser_layout.addWidget(self.browser)
        browser_layout.addWidget(self.open_button)

        self.toolbar_content = QWidget()
        self.toolbar_content.setObjectName(f"{pane_name}PdfToolbar")
        self.toolbar_content.setStyleSheet("""
            QToolButton {
                border: 1px solid transparent; border-radius: 4px;
                background: transparent; padding: 3px 2px;
            }
            QToolButton::menu-indicator { image: none; width: 0; }
            QToolButton:hover, QToolButton:checked { background: palette(highlight); }
            QToolButton:focus { border-color: palette(placeholder-text); }
            QSpinBox { padding: 2px 3px; }
        """)

        def tool(name, text, description, callback=None):
            button = QToolButton()
            button.setObjectName(f"{pane_name}{name}Button")
            button.setText(text)
            button.setToolTip(description)
            button.setAccessibleName(description)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if callback:
                button.clicked.connect(callback)
            return button

        self.back_button = tool("BackToFiles", "Files", "Back to files", self.show_files)
        self.back_button.setArrowType(Qt.ArrowType.LeftArrow)
        self.back_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self._file_name = ""
        self.file_title_label = QLabel()
        self.file_title_label.setObjectName(f"{pane_name}PdfTitle")
        self.file_title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.file_title_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.file_title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.file_title_label.setMinimumWidth(56)
        self.replace_button = tool("ReplacePdf", "Replace…", "Replace PDF", self._replace_current_file)

        self.previous_page_button = tool("PreviousPage", "", "Previous page", self.previous_page)
        self.previous_page_button.setArrowType(Qt.ArrowType.LeftArrow)
        self.next_page_button = tool("NextPage", "", "Next page", self.next_page)
        self.next_page_button.setArrowType(Qt.ArrowType.RightArrow)
        self.page_spin = QSpinBox()
        self.page_spin.setObjectName(f"{pane_name}PageSpin")
        self.page_spin.setAccessibleName("Page number")
        self.page_spin.setToolTip("Jump to page")
        self.page_spin.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.page_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.page_spin.setKeyboardTracking(False)
        self.page_spin.setRange(1, 1)
        self.page_spin.setMinimumWidth(34)
        self.page_spin.valueChanged.connect(self.jump_to_page)
        self.page_count_label = QLabel("/ 0")
        self.zoom_out_button = tool("PdfZoomOut", "−", "Zoom out", self.zoom_out)
        self.zoom_in_button = tool("PdfZoomIn", "+", "Zoom in", self.zoom_in)
        self.reset_zoom_button = tool("PdfResetZoom", "100%", "Reset to 100%", self.reset_zoom)
        self.fit_page_button = tool("FitPage", "Fit page", "Fit page", self.fit_page)
        self.fit_width_button = tool("FitWidth", "Fit width", "Fit width", self.fit_width)
        self.find_button = tool("PdfFind", "Find", "Find in PDF (Ctrl+F)")
        self.find_button.setCheckable(True)
        self.find_button.toggled.connect(self._toggle_find)

        self.more_button = tool("PdfMore", "…", "More PDF tools")
        for button in (self.zoom_out_button, self.zoom_in_button, self.more_button):
            button.setFixedWidth(26)
        self.reset_zoom_button.setFixedWidth(max(
            self.reset_zoom_button.fontMetrics().horizontalAdvance(text) for text in ("Width", "100%", "400%")
        ) + 10)
        self.more_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.more_button)
        self.more_button.setMenu(menu)
        self.fit_page_action = menu.addAction("Fit page", self.fit_page)
        self.fit_width_action = menu.addAction("Fit width", self.fit_width)
        self.rotate_action = menu.addAction("Rotate clockwise", self.rotation.rotate_clockwise)

        self.navigation_row = QHBoxLayout()
        compact_layout(self.navigation_row)
        self.navigation_row.setSpacing(2)
        self.file_row = QHBoxLayout()
        self.page_row = QHBoxLayout()
        for row in (self.file_row, self.page_row):
            row.setSpacing(2)
        self.navigation_row.addLayout(self.file_row, 1)
        self.navigation_row.addLayout(self.page_row)
        self.file_row.addWidget(self.back_button)
        self.file_row.addWidget(self.file_title_label, 1)
        self.file_row.addWidget(self.replace_button)
        for widget in (
            self.previous_page_button, self.page_spin, self.page_count_label,
            self.next_page_button, self.zoom_out_button, self.reset_zoom_button,
            self.zoom_in_button, self.fit_page_button, self.fit_width_button,
            self.find_button, self.more_button,
        ):
            self.page_row.addWidget(widget)

        self.search_panel = QWidget()
        self.search_panel.hide()
        self.search_edit = QLineEdit()
        self.search_edit.setObjectName(f"{pane_name}PdfSearchEdit")
        self.search_edit.setPlaceholderText("Find in PDF")
        self.search_edit.setMinimumWidth(84)
        self.search_edit.textChanged.connect(self._search_text_changed)
        self.search_edit.returnPressed.connect(self.next_search_result)
        self.previous_result_button = tool("PreviousSearch", "", "Previous match", self.previous_search_result)
        self.previous_result_button.setArrowType(Qt.ArrowType.UpArrow)
        self.next_result_button = tool("NextSearch", "", "Next match", self.next_search_result)
        self.next_result_button.setArrowType(Qt.ArrowType.DownArrow)
        self.clear_search_button = tool("ClearSearch", "Clear", "Clear search", self.search_edit.clear)
        self.close_find_button = tool("CloseSearch", "×", "Close find (Esc)", self.find_button.click)
        self.search_result_label = QLabel("0 results")
        search_row = QHBoxLayout(self.search_panel)
        compact_layout(search_row)
        search_row.addWidget(self.search_edit, 1)
        search_row.addWidget(self.search_result_label)
        search_row.addWidget(self.previous_result_button)
        search_row.addWidget(self.next_result_button)
        search_row.addWidget(self.clear_search_button)
        search_row.addWidget(self.close_find_button)

        toolbar_layout = QVBoxLayout(self.toolbar_content)
        compact_layout(toolbar_layout)
        toolbar_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        toolbar_layout.addLayout(self.navigation_row)
        toolbar_layout.addWidget(self.search_panel)
        self.toolbar_content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.toolbar_scroll = QScrollArea()
        self.toolbar_scroll.setObjectName(f"{pane_name}PdfToolbarScroll")
        self.toolbar_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.toolbar_scroll.setWidgetResizable(True)
        self.toolbar_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.toolbar_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.toolbar_scroll.setMinimumWidth(0)
        self.toolbar_scroll.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.toolbar_scroll.setWidget(self.toolbar_content)
        self.toolbar_scroll.horizontalScrollBar().rangeChanged.connect(self._size_toolbar)
        self._size_toolbar()

        self.document_state_label = QLabel("Loading PDF…")
        self.document_state_label.setObjectName(f"{pane_name}PdfStateLabel")
        self.document_state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.document_state_label.setWordWrap(True)
        self.document_stack = QStackedWidget()
        self.document_stack.addWidget(self.pdf_view)
        self.document_stack.addWidget(self.document_state_label)
        pdf_page = QWidget()
        pdf_layout = QVBoxLayout(pdf_page)
        pdf_layout.setContentsMargins(0, 0, 0, 0)
        pdf_layout.addWidget(self.toolbar_scroll)
        pdf_layout.addWidget(self.document_stack, 1)

        self.mode_stack = QStackedWidget()
        self.mode_stack.setObjectName(f"{pane_name}PaneStack")
        self.mode_stack.addWidget(browser_page)
        self.mode_stack.addWidget(pdf_page)
        self.mode_stack.setMinimumWidth(0)
        self.mode_stack.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
        )

        layout = QVBoxLayout(self)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        compact_layout(layout, margin=CONTROL_SPACING)
        for inner in (browser_layout, pdf_layout):
            compact_layout(inner)
        layout.addWidget(self.mode_stack, 1)

        self._document_controls = (
            self.previous_page_button,
            self.next_page_button,
            self.page_spin,
            self.zoom_out_button,
            self.zoom_in_button,
            self.reset_zoom_button,
            self.fit_page_button,
            self.fit_width_button,
            self.find_button,
            self.more_button,
            self.search_edit,
            self.previous_result_button,
            self.next_result_button,
            self.clear_search_button,
        )
        self.document.statusChanged.connect(self._document_status_changed)
        self.document.pageCountChanged.connect(self._page_count_changed)
        self.pdf_view.pageNavigator().currentPageChanged.connect(
            self._current_page_changed
        )
        self.search_model.countChanged.connect(self._search_count_changed)
        self._set_document_controls_enabled(False)
        self.replace_button.setVisible(False)
        if preview:
            self.back_button.hide()
        else:
            self.refresh_browser()
        self._install_interaction_tracking()
        self.set_active(False)

    @property
    def current_page(self) -> int:
        return self.pdf_view.pageNavigator().currentPage()

    @property
    def zoom_factor(self) -> float:
        return self._zoom_factor

    def _size_toolbar(self) -> None:
        bar = self.toolbar_scroll.horizontalScrollBar()
        height = self.toolbar_content.sizeHint().height()
        if bar.maximum() > 0:
            height += bar.sizeHint().height()
        self.toolbar_scroll.setFixedHeight(height)

    def show_find(self) -> None:
        if self.mode == "pdf" and self.find_button.isEnabled():
            if self.find_button.isChecked():
                self._toggle_find(True)
            else:
                self.find_button.setChecked(True)

    def _toggle_find(self, visible: bool) -> None:
        self.search_panel.setVisible(visible)
        self._size_toolbar()
        if visible:
            self.search_edit.setFocus()
            self.search_edit.selectAll()
            self.toolbar_scroll.horizontalScrollBar().setValue(0)
        else:
            self.search_edit.clear()
            self.pdf_view.setFocus()

    def set_active(self, active: bool) -> None:
        if getattr(self, "_active", None) == active:
            return
        self._active = active
        border = "palette(highlight)" if active else "transparent"
        self.setStyleSheet(
            f"#{self.objectName()} {{ border: 1px solid {border}; }}"
        )

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self.file_title_label and event.type() == QEvent.Type.Resize:
            self._update_file_title()
        elif watched is self.toolbar_scroll and event.type() == QEvent.Type.Resize:
            width = self.toolbar_scroll.width()
            # Measure text before deciding how much of the toolbar can stay inline.
            wide_text = self.find_button.sizeHint().width() > 55
            compact = width < (840 if wide_text else 600)
            stacked = width < (570 if wide_text else 430)
            self.back_button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly if wide_text and width < 355
                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
            if stacked != (self.navigation_row.direction() == QHBoxLayout.Direction.TopToBottom):
                self.navigation_row.setDirection(
                    QHBoxLayout.Direction.TopToBottom if stacked else QHBoxLayout.Direction.LeftToRight
                )
                # Keep the filename and search together above the page and zoom controls.
                source, target = (self.page_row, self.file_row) if stacked else (self.file_row, self.page_row)
                for button in (self.find_button, self.more_button):
                    source.removeWidget(button)
                    target.addWidget(button)
                self.file_title_label.setMinimumWidth(100 if stacked else 56)
                self._size_toolbar()
            self.fit_page_button.setVisible(not compact)
            self.fit_width_button.setVisible(not compact)
            self.fit_page_action.setVisible(compact)
            self.fit_width_action.setVisible(compact)
        elif watched is self.toolbar_content and event.type() == QEvent.Type.LayoutRequest:
            self._size_toolbar()
        elif (watched is self.search_edit and event.type() == QEvent.Type.KeyPress
              and event.key() == Qt.Key.Key_Escape):
            self.find_button.setChecked(False)
            return True
        if event.type() in (
            QEvent.Type.FocusIn,
            QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel,
        ):
            self.interaction_occurred.emit()
        return super().eventFilter(watched, event)

    def _update_file_title(self) -> None:
        self.file_title_label.setText(self.file_title_label.fontMetrics().elidedText(
            self._file_name, Qt.TextElideMode.ElideMiddle, self.file_title_label.width()
        ))

    def refresh_browser(
        self,
        *,
        focus_module: LibraryModule | None = None,
        highlighted_file_ids: Iterable[str] | None = None,
    ) -> None:
        if focus_module is not None:
            self._focus_module = focus_module
        if highlighted_file_ids is not None:
            self._highlighted_file_ids = tuple(highlighted_file_ids)
        self.browser.populate(
            focus_module=self._focus_module,
            highlighted_file_ids=self._highlighted_file_ids,
        )
        self._browser_selection_changed(self.browser.currentItem(), None)

    def open_selected_file(self) -> None:
        file_id = self.browser.selected_file_id()
        if file_id is not None:
            self.open_managed_file(file_id)

    def open_managed_file(self, file_id: str) -> bool:
        managed_file = self.library_service.get_file(file_id)
        self._release_document()
        self.current_file_id = managed_file.id
        self._file_name = managed_file.relative_path.name
        self._update_file_title()
        self.file_title_label.setToolTip(managed_file.relative_path.as_posix())
        self.mode = "pdf"
        self.mode_stack.setCurrentIndex(1)
        self.mode_changed.emit(self.mode)
        self._reset_document_state()

        path = self.library_service.path_for_file(file_id)
        if (
            managed_file.availability is FileAvailability.MISSING
            or not path.is_file()
        ):
            self._show_error(
                "This PDF is missing. Restore it in the managed library to preview it here."
                if self.preview else
                "This managed PDF is missing. Use Replace to restore it, or return to Files."
            )
            self.replace_button.setVisible(not self.preview)
            return False

        self.document_state_label.setText("Loading PDF…")
        self.document_stack.setCurrentWidget(self.document_state_label)
        error = self.document.load(str(path))
        if error != QPdfDocument.Error.None_:
            self._show_pdf_error(error)
            return False
        self._document_status_changed(self.document.status())
        self.file_opened.emit(file_id)
        return True

    def show_files(self) -> None:
        self._release_document()
        self.current_file_id = None
        self.mode = "files"
        self.mode_stack.setCurrentIndex(0)
        self.mode_changed.emit(self.mode)

    def previous_page(self) -> None:
        self.jump_to_page(self.current_page)

    def next_page(self) -> None:
        self.jump_to_page(self.current_page + 2)

    def jump_to_page(self, page_number: int) -> None:
        if (
            self._updating_page
            or self.document.status() != QPdfDocument.Status.Ready
        ):
            return
        page_count = self.document.pageCount()
        if page_count <= 0:
            return
        page_index = max(0, min(page_number - 1, page_count - 1))
        self.pdf_view.pageNavigator().jump(page_index, QPointF(0, 0))

    def set_comparison_mode(self, enabled: bool) -> None:
        """Fit paired documents without overriding a deliberate zoom choice."""
        self._comparison = enabled
        if not self._manual_zoom and self.mode == "pdf":
            self._default_zoom()

    def _default_zoom(self) -> None:
        self._manual_zoom = False
        self._zoom_factor = self.DEFAULT_ZOOM_FACTOR
        self.pdf_view.setZoomFactor(self._zoom_factor)
        mode = QPdfView.ZoomMode.FitToWidth if self._comparison else QPdfView.ZoomMode.Custom
        self.pdf_view.setZoomMode(mode)
        self.reset_zoom_button.setText("Width" if self._comparison else "100%")

    def _display_zoom(self) -> float:
        # Qt keeps the previous custom factor when fitting. Step from the
        # size actually being shown so minus never enlarges a fitted page.
        view = self.pdf_view
        if view.zoomMode() == QPdfView.ZoomMode.Custom:
            return self._zoom_factor
        page = self.document.pagePointSize(self.current_page)
        if page.isEmpty():
            return self._zoom_factor
        viewport = view.viewport().rect().marginsRemoved(view.documentMargins())
        width = viewport.width() * 72 / (view.logicalDpiX() * page.width())
        if view.zoomMode() == QPdfView.ZoomMode.FitToWidth:
            return width
        height = viewport.height() * 72 / (view.logicalDpiY() * page.height())
        return min(width, height)

    def zoom_in(self) -> None:
        self._set_custom_zoom(self._display_zoom() * self.ZOOM_STEP)

    def zoom_out(self) -> None:
        self._set_custom_zoom(self._display_zoom() / self.ZOOM_STEP)

    def reset_zoom(self) -> None:
        self._set_custom_zoom(self.DEFAULT_ZOOM_FACTOR)

    def fit_page(self) -> None:
        self._manual_zoom = True
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
        self.reset_zoom_button.setText("Page")

    def fit_width(self) -> None:
        self._manual_zoom = True
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.reset_zoom_button.setText("Width")

    def next_search_result(self) -> None:
        self._move_search_result(1)

    def previous_search_result(self) -> None:
        self._move_search_result(-1)

    def closeEvent(self, event) -> None:
        self._release_document()
        super().closeEvent(event)

    def _install_interaction_tracking(self) -> None:
        self.installEventFilter(self)
        for widget in self.findChildren(QWidget):
            widget.installEventFilter(self)

    def _browser_selection_changed(
        self,
        current: QTreeWidgetItem | None,
        previous: QTreeWidgetItem | None,
    ) -> None:
        del current, previous
        self.open_button.setEnabled(self.browser.selected_file_id() is not None)

    def _reset_document_state(self) -> None:
        self.find_button.setChecked(False)
        self.toolbar_scroll.horizontalScrollBar().setValue(0)
        self.search_edit.clear()
        self.pdf_view.setCurrentSearchResultIndex(-1)
        self._default_zoom()
        self._updating_page = True
        try:
            self.page_spin.setRange(1, 1)
            self.page_spin.setValue(1)
        finally:
            self._updating_page = False
        self.page_count_label.setText("/ 0")
        self.search_result_label.setText("0 results")
        self._set_document_controls_enabled(False)
        self.replace_button.setVisible(False)

    def _release_document(self) -> None:
        self._releasing_document = True
        try:
            self.search_model.setSearchString("")
            self.pdf_view.setCurrentSearchResultIndex(-1)
            self.pdf_view.pageNavigator().clear()
            self.document.close()
            self.rotation.reset()
        finally:
            self._releasing_document = False

    def _document_status_changed(self, status: QPdfDocument.Status) -> None:
        if self._releasing_document or self.mode != "pdf":
            return
        if status == QPdfDocument.Status.Ready:
            self.document_stack.setCurrentWidget(self.pdf_view)
            self._set_document_controls_enabled(True)
            self.replace_button.setVisible(False)
            self._page_count_changed(self.document.pageCount())
            if self.document.pageCount():
                self.jump_to_page(1)
        elif status == QPdfDocument.Status.Error:
            self._show_pdf_error(self.document.error())
        elif status in (QPdfDocument.Status.Loading, QPdfDocument.Status.Unloading):
            self.document_state_label.setText("Loading PDF…")
            self.document_stack.setCurrentWidget(self.document_state_label)

    def _show_pdf_error(self, error: QPdfDocument.Error) -> None:
        self._show_error(PDF_ERROR_MESSAGES.get(error, PDF_ERROR_MESSAGES[QPdfDocument.Error.Unknown]))
        self.replace_button.setVisible(not self.preview)

    def _show_error(self, message: str) -> None:
        self.document_state_label.setText(message)
        self.document_stack.setCurrentWidget(self.document_state_label)
        self._set_document_controls_enabled(False)

    def _page_count_changed(self, page_count: int) -> None:
        self._updating_page = True
        try:
            self.page_spin.setRange(1, max(1, page_count))
        finally:
            self._updating_page = False
        self.page_count_label.setText(f"/ {page_count}")
        self._current_page_changed(self.current_page)

    def _current_page_changed(self, page_index: int) -> None:
        page_count = self.document.pageCount()
        self._updating_page = True
        try:
            self.page_spin.setValue(max(1, min(page_index + 1, max(1, page_count))))
        finally:
            self._updating_page = False
        self.previous_page_button.setEnabled(page_count > 0 and page_index > 0)
        self.next_page_button.setEnabled(
            page_count > 0 and page_index < page_count - 1
        )

    def _set_custom_zoom(self, factor: float) -> None:
        self._manual_zoom = True
        self._zoom_factor = max(
            self.MIN_ZOOM_FACTOR, min(factor, self.MAX_ZOOM_FACTOR)
        )
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.pdf_view.setZoomFactor(self._zoom_factor)
        self.reset_zoom_button.setText(f"{round(self._zoom_factor * 100)}%")

    def _search_text_changed(self, text: str) -> None:
        self.search_model.setSearchString(text)
        self.pdf_view.setCurrentSearchResultIndex(-1)
        self._search_count_changed()

    def _search_count_changed(self) -> None:
        count = self.search_model.count()
        self.search_result_label.setText(
            f"{count} result{'s' if count != 1 else ''}"
        )
        enabled = bool(self.search_edit.text()) and count > 0
        self.previous_result_button.setEnabled(enabled)
        self.next_result_button.setEnabled(enabled)

    def _move_search_result(self, offset: int) -> None:
        count = self.search_model.count()
        if count <= 0:
            return
        current = self.pdf_view.currentSearchResultIndex()
        if current < 0:
            target = 0 if offset > 0 else count - 1
        else:
            target = (current + offset) % count
        self.pdf_view.setCurrentSearchResultIndex(target)
        link = self.search_model.resultAtIndex(target)
        if link.isValid():
            self.pdf_view.pageNavigator().jump(link)

    def _set_document_controls_enabled(self, enabled: bool) -> None:
        for control in self._document_controls:
            control.setEnabled(enabled)
        if enabled:
            self._current_page_changed(self.current_page)
            self._search_count_changed()

    def _replace_current_file(self) -> None:
        if self.current_file_id is None:
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "Replace managed PDF", "", "PDF files (*.pdf)"
        )
        if not filename:
            return
        file_id = self.current_file_id
        try:
            if not confirm_pdf_replacement(self, self.library_service, file_id):
                return
            self._release_document()
            self.library_service.replace_file(file_id, Path(filename))
        except LibraryError as error:
            self.open_managed_file(file_id)
            QMessageBox.warning(self, "Replace PDF", str(error))
            return
        self.refresh_browser()
        self.open_managed_file(file_id)
