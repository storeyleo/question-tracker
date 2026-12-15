from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QMimeData, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QDrag
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLayout,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QMenu, QTabWidget, QToolButton, QSizePolicy,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from question_tracker.application.home_view import (
    HomeSnapshot,
    ModuleSummary,
    build_home_snapshot,
)
from question_tracker.application.library_service import DestinationConflictError, LibraryError, LibraryService
from question_tracker.application.tracking_service import TrackingService
from question_tracker.domain.library import (
    DocumentType,
    FileAvailability,
    FileRole,
    LibraryModule,
    ManagedFile,
)
from question_tracker.domain.tracking import QuestionSet, SetupState
from question_tracker.paths import ApplicationPaths
from question_tracker.ui.import_dialog import ImportPdfDialog
from question_tracker.ui.file_recovery import confirm_pdf_replacement
from question_tracker.application.solution_links import SolutionLinks
from question_tracker.ui.reference_dialog import LinkPdfsDialog, ReferenceDialog
from question_tracker.ui.layout_spacing import (
    PAGE_MARGIN,
    compact_layout,
)
from question_tracker.ui.pdf_pane import ManagedPdfBrowser
from question_tracker.ui.question_editor import QuestionEditorDialog
from question_tracker.ui.preferences import UiPreferences
from question_tracker.application.module_group_service import ModuleGroupService, ModuleGroupError
from question_tracker.ui.shell import NameDisclosure, NameLabel
from question_tracker.ui.module_organisation import ModuleDropArea, ModuleRow


class LibraryLinkBrowser(ManagedPdfBrowser):
    """Internal copy-action drag. Never let the tree move or delete file items."""
    link_requested = Signal(str, str)
    mime_type = "application/x-question-tracker-solution"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDragDropMode(self.DragDropMode.DragDrop)
        self.setAutoExpandDelay(500)

    def startDrag(self, actions):
        key = self.selected_file_id()
        if key and self.library_service.get_file(key).document_type == DocumentType.SOLUTION:
            mime = QMimeData()
            mime.setData(self.mime_type, key.encode())
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.setPixmap(self.viewport().grab(self.visualItemRect(self.currentItem())))
            drag.exec(Qt.DropAction.CopyAction)

    def dragEnterEvent(self, event):
        if event.source() is self and event.mimeData().hasFormat(self.mime_type):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragMoveEvent(self, event):
        if event.source() is self:
            super().dragMoveEvent(event)
            event.acceptProposedAction()

    def dropEvent(self, event):
        item = self.itemAt(event.position().toPoint())
        if event.source() is self and item and item.data(0, self.FILE_ID_ROLE):
            key = bytes(event.mimeData().data(self.mime_type)).decode()
            event.acceptProposedAction()
            self.link_requested.emit(key, item.data(0, self.FILE_ID_ROLE))
        else:
            event.ignore()


class HomeScreen(QWidget):
    """The module directory and the library tools hosted by the shell."""
    links_changed = Signal()
    library_requested = Signal(int)
    structure_changed = Signal()

    def __init__(
        self,
        service: TrackingService,
        paths: ApplicationPaths,
        parent: QWidget | None = None,
        *,
        open_tracker: Callable[[str], None] | None = None,
        open_marking: Callable[[str | None], None] | None = None,
        open_file_marking: Callable[[str], None] | None = None,
        library_service: LibraryService | None = None,
        preferences: UiPreferences | None = None,
        expanded_roots: set[tuple[str, ...]] | None = None,
    ) -> None:
        super().__init__(parent)
        self.preferences = preferences or UiPreferences()
        self.module_groups = ModuleGroupService(service.database)
        self.service = service
        self.paths = paths
        self.open_tracker = open_tracker
        self.open_marking = open_marking
        self.open_file_marking = open_file_marking
        self.library_service = library_service or LibraryService(
            service.database, paths.managed_library_root
        )
        self.snapshot = HomeSnapshot((), (), ())
        self.module_cards: dict[tuple[str, str], ModuleRow] = {}
        self.refresh_action = QAction("Refresh library", self)
        self.refresh_action.triggered.connect(self._refresh_and_suggest)
        self.marking_action = QAction("New marking workspace", self)
        self.marking_action.setEnabled(open_marking is not None)
        self.marking_action.triggered.connect(lambda: open_marking(None))

        heading = NameLabel("Question Tracker")
        heading.setObjectName("homeHeading")
        heading.set_name("Question Tracker")
        heading.setToolTip("Question Tracker")
        heading.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.module_container = QWidget()
        self.module_container.setMaximumWidth(760)
        self.module_card_layout = QVBoxLayout(self.module_container)
        self.module_card_layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        compact_layout(self.module_card_layout)
        self.module_card_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.module_scroll = QScrollArea()
        self.module_scroll.setWidgetResizable(True)
        self.module_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.module_scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
        self.module_scroll.setWidget(self.module_container)
        self.module_scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.module_scroll.setObjectName("moduleDirectory")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.module_scroll)
        self.module_card_layout.setContentsMargins(24, 28, 24, 32)
        self.module_card_layout.setSpacing(12)
        self.module_card_layout.addWidget(heading)
        self.module_scroll.setFrameShape(QFrame.Shape.NoFrame)

        self.library_browser = LibraryLinkBrowser(
            self.library_service,
            expanded_roots=expanded_roots if expanded_roots is not None else set(),
        )
        self.library_browser.link_requested.connect(self._drop_solution)
        self.library_browser.setObjectName("homeLibraryBrowser")
        self.library_browser.currentItemChanged.connect(
            self._browser_selection_changed
        )
        self.library_browser.file_activated.connect(self._open_browser_file_marking)
        self.selected_file_label = QLabel("Select a managed PDF")
        self.selected_file_label.setObjectName("homeSelectedFileLabel")
        self.selected_file_label.setTextFormat(Qt.TextFormat.PlainText)
        self.selected_file_label.setWordWrap(True)
        self.selected_file_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.quick_tracker_button = QPushButton("Open Question Tracker")
        self.quick_tracker_button.setObjectName("homeBrowserTrackerButton")
        self.quick_tracker_button.clicked.connect(self._open_browser_file_tracker)
        self.quick_marking_button = QPushButton("Open Marking")
        self.quick_marking_button.setObjectName("homeBrowserMarkingButton")
        self.quick_marking_button.clicked.connect(
            lambda checked=False: self._open_browser_file_marking()
        )
        self.quick_setup_button = QPushButton("Set Up / Edit Questions")
        self.quick_setup_button.setObjectName("homeBrowserSetupButton")
        self.quick_setup_button.clicked.connect(self._edit_browser_question_set)
        self.quick_replace_button = QPushButton("Replace PDF...")
        self.quick_replace_button.setObjectName("homeBrowserReplaceButton")
        self.quick_replace_button.clicked.connect(self._replace_browser_file)
        self.references_button = QPushButton("Manage References...")
        self.references_button.setObjectName("homeManageReferencesButton")
        self.references_button.clicked.connect(self._manage_references)
        browser_actions = QVBoxLayout()
        for button in (
            self.quick_tracker_button,
            self.quick_marking_button,
            self.quick_setup_button,
            self.quick_replace_button,
            self.references_button,
        ):
            browser_actions.addWidget(button)
        browser_group = QWidget()
        browser_layout = QVBoxLayout(browser_group)
        path = QLineEdit(str(paths.managed_library_root))
        path.setObjectName("libraryPath")
        path.setAccessibleName("Managed library path")
        path.setReadOnly(True)
        path.setToolTip(path.text())
        path.setCursorPosition(len(path.text()))
        browser_layout.addWidget(path)
        browser_layout.addWidget(self.library_browser, 1)
        browser_layout.addWidget(self.selected_file_label)
        browser_layout.addLayout(browser_actions)

        self.needs_setup_tree = QTreeWidget()
        self.needs_setup_tree.setObjectName("needsSetupTree")
        self.needs_setup_tree.setColumnCount(5)
        self.needs_setup_tree.setRootIsDecorated(False)
        self.needs_setup_tree.header().setStretchLastSection(False)
        self.needs_setup_tree.itemDoubleClicked.connect(self._setup_item)
        self.needs_setup_tree.setHeaderLabels(
            ("Year", "Module", "Document", "Type / status", "")
        )
        needs_group = QWidget()
        needs_layout = QVBoxLayout(needs_group)
        needs_layout.addWidget(self.needs_setup_tree)

        # Keep the existing all-set selector as a compact navigation convenience.
        self.question_set_list = QListWidget()
        self.question_set_list.setObjectName("questionSetList")
        self.question_set_list.setWordWrap(True)
        self.question_set_list.itemDoubleClicked.connect(self._open_item)
        self.open_button = QPushButton("Open selected")
        self.open_button.setObjectName("openQuestionSetButton")
        self.open_button.clicked.connect(self.open_selected_question_set)
        self.marking_button = QPushButton("Mark selected")
        self.marking_button.setObjectName("openMarkingFromHomeButton")
        self.marking_button.setEnabled(open_marking is not None)
        if open_marking is not None:
            self.marking_button.clicked.connect(self.open_marking_workspace)
        all_sets_group = QWidget()
        all_sets_layout = QVBoxLayout(all_sets_group)
        all_sets_layout.addWidget(self.question_set_list)
        all_sets_actions = QHBoxLayout()
        all_sets_actions.addWidget(self.open_button)
        all_sets_actions.addWidget(self.marking_button)
        all_sets_actions.addStretch()
        all_sets_layout.addLayout(all_sets_actions)

        self.library_tabs = QTabWidget(self)
        self.library_tabs.setObjectName("libraryTabs")
        self.library_tabs.hide()
        self.library_tabs.addTab(browser_group, "Files")
        self.library_tabs.addTab(needs_group, "Needs setup")
        self.library_tabs.addTab(all_sets_group, "All sets")
        for group in (browser_group, needs_group, all_sets_group):
            compact_layout(group.layout(), margin=PAGE_MARGIN)
        for row in (browser_actions, all_sets_actions):
            compact_layout(row)
        for tree in (self.library_browser, self.needs_setup_tree):
            tree.setAlternatingRowColors(True)
            tree.setFrameShape(QFrame.Shape.NoFrame)
        self.question_set_list.setFrameShape(QFrame.Shape.NoFrame)

        self.import_actions = {}
        for kind in (DocumentType.PROBLEM_SHEET, DocumentType.SOLUTION, DocumentType.PAST_PAPER):
            action = QAction(kind.value.replace("_", " ").title() + "…", self)
            action.triggered.connect(lambda checked=False, k=kind: self._open_import_dialog(k))
            self.import_actions[kind] = action
        self.create_year_action = QAction("New year…", self)
        self.create_year_action.triggered.connect(self._create_year)
        self.create_module_action = QAction("New module…", self)
        self.create_module_action.triggered.connect(self._create_module)
        self.create_group_action = QAction("New group…", self)
        self.create_group_action.triggered.connect(self._choose_group_year)
        self.refresh()

    def _choose_group_year(self):
        years = list(self.snapshot.years)
        if not years:
            QMessageBox.information(self, "New group", "Create a year first.")
            return
        year, ok = QInputDialog.getItem(self, "New group", "Year", years, editable=False)
        if ok:
            self._create_module_group(year)

    def refresh(self) -> None:
        selected_id = self._selected_question_set_id()
        positions = [(view.verticalScrollBar(), view.verticalScrollBar().value())
                     for view in (self.library_browser, self.needs_setup_tree, self.question_set_list)]
        try:
            scan_result = self.library_service.refresh()
            folders = self.library_service.list_folders()
        except LibraryError as error:
            QMessageBox.warning(self, "Refresh Library", str(error))
            return
        self.snapshot = build_home_snapshot(
            self.service, self.library_service, scan_result
        )
        self._populate_module_cards()
        self.library_browser.populate(
            years=self.snapshot.years,
            modules=(summary.module for summary in self.snapshot.modules),
            folders=folders,
        )
        self._populate_needs_setup()
        self._populate_question_sets(selected_id)
        for bar, value in positions:
            bar.setValue(value)
        self._browser_selection_changed(self.library_browser.currentItem(), None)

    def open_selected_question_set(self) -> None:
        question_set_id = self._selected_question_set_id()
        if question_set_id is None:
            return
        question_set = self.service.get_question_set(question_set_id)
        if (
            question_set.setup_state is SetupState.READY
            and self.open_tracker is not None
        ):
            self.open_tracker(question_set_id)
            return
        self._edit_question_set(question_set_id)

    def open_marking_workspace(self) -> None:
        if self.open_marking is not None:
            self.open_marking(self._selected_question_set_id())

    def _populate_module_cards(self) -> None:
        while self.module_card_layout.count() > 1:
            widget = self.module_card_layout.takeAt(1).widget()
            widget.hide()
            widget.deleteLater()
        self.module_cards = {}
        self.module_sections = {}
        groups, assignments = self.module_groups.snapshot()
        years = set(self.snapshot.years) | {s.module.year_name for s in self.snapshot.modules}
        if not years:
            hint = QLabel("Create a year from the File menu to start organising your modules.")
            hint.setWordWrap(True)
            self.module_card_layout.addWidget(hint)
        for year in sorted(years, key=str.casefold):
            section = ModuleDropArea(year, None)
            section.year_target = True
            section.module_dropped.connect(self._drop_module)
            layout = QVBoxLayout(section)
            compact_layout(layout)
            contents = QWidget(section)
            body = QVBoxLayout(contents)
            body.setContentsMargins(16, 0, 0, 0)
            body.setSpacing(4)
            key = year.casefold().encode().hex() or "other"
            heading = self._disclosure(year or "Other", contents, "year/" + key, "moduleYearHeading")
            self._group_menu(heading, year)
            layout.addWidget(heading)
            layout.addWidget(contents)
            year_groups = [g for g in groups if g.year_key == year.casefold()]
            order = self._ordered_modules(year)
            summaries = sorted((s for s in self.snapshot.modules if s.module.year_name == year),
                               key=lambda s: order.index(s.module.module_name))
            for group in [*year_groups, None]:
                group_id = group.id if group else None
                area = ModuleDropArea(year, group_id)
                area.module_dropped.connect(self._drop_module)
                self.module_sections[(year, group_id)] = area
                column = QVBoxLayout(area)
                compact_layout(column)
                rows = QWidget(area)
                items = QVBoxLayout(rows)
                items.setContentsMargins(16 if year_groups else 0, 0, 0, 0)
                items.setSpacing(1)
                if year_groups:
                    title = group.name if group else "Ungrouped"
                    toggle = self._disclosure(title, rows, "group/" + (group_id or key), "moduleGroupHeading")
                    self._group_menu(toggle, year, group)
                    column.addWidget(toggle)
                for summary in summaries:
                    module = summary.module
                    if assignments.get((year.casefold(), module.module_name.casefold())) != group_id:
                        continue
                    row = self._module_row(summary, year_groups)
                    self.module_cards[(year, module.module_name)] = row
                    items.addWidget(row)
                if not summaries and not year_groups:
                    items.addWidget(QLabel("No modules yet"))
                column.addWidget(rows)
                body.addWidget(area)
            self.module_card_layout.addWidget(section)
        self.module_container.updateGeometry()

    def _disclosure(self, title, contents, key, name):
        button = NameDisclosure()
        button.setMinimumWidth(1)
        button.setToolTip(title)
        button.setObjectName(name)
        button.setText(title.replace("&", "&&"))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setCheckable(True)
        setting = "ui/v1/home/" + key
        def display(expanded):
            button.setArrowType(Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow)
            contents.setVisible(expanded)
        button.setChecked(self.preferences.settings.value(setting, True, type=bool))
        display(button.isChecked())
        button.toggled.connect(display)
        button.toggled.connect(lambda value: self.preferences.settings.setValue(setting, value))
        return button

    def _group_menu(self, button, year, group=None):
        menu = QMenu(button)
        menu.addAction("New group…", lambda: self._create_module_group(year))
        menu.addAction(self.create_module_action)
        if group:
            menu.addSeparator()
            menu.addAction("Rename group…", lambda: self._rename_module_group(group))
            menu.addAction("Delete group…", lambda: self._delete_module_group(group))
        button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        button.customContextMenuRequested.connect(lambda pos: menu.popup(button.mapToGlobal(pos)))

    def _module_row(self, summary: ModuleSummary, groups):
        module = summary.module
        row = ModuleRow(module)
        row.summary = summary
        sheets, papers = summary.problem_sheets, summary.past_papers
        row.setToolTip(
            f"{module.module_name}\nProblem Sheets: {sheets.complete} / {sheets.total} attempted · {sheets.mastered} mastered\n"
            f"Past Papers: {papers.complete} / {papers.total} attempted · {papers.mastered} mastered\n"
            f"Needs setup: {summary.needs_setup_count}"
        )
        def activate():
            ready = summary.first_ready_question_set_id
            if ready and self.open_tracker:
                self.open_tracker(ready)
            elif summary.needs_setup_count:
                for index, item in enumerate(self.snapshot.needs_setup):
                    if item.module == module:
                        self.needs_setup_tree.setCurrentItem(self.needs_setup_tree.topLevelItem(index))
                        break
                self.library_requested.emit(1)
            else:
                browse()

        def browse():
            folder = self.library_browser.folder_item((module.year_name, module.module_name))
            if folder:
                folder.setExpanded(True)
                self.library_browser.setCurrentItem(folder)
            self.library_requested.emit(0)

        row.clicked.connect(activate)
        menu = QMenu(row)
        menu.addAction("Open module", activate)
        menu.addAction("Show in library", browse)
        if groups:
            move = menu.addMenu("Move to group")
            for group in [*groups, None]:
                target = group.id if group else None
                move.addAction(group.name if group else "Ungrouped",
                               lambda checked=False, g=target: self._assign_module_group(module, g))
        menu.addAction("New group…", lambda: self._create_module_group(module.year_name))
        row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        row.customContextMenuRequested.connect(lambda pos: menu.popup(row.mapToGlobal(pos)))
        return row

    def _create_module_group(self, year: str) -> None:
        name, accepted = QInputDialog.getText(self, "New Group", "Group name:")
        if accepted:
            self._group_change(lambda: self.module_groups.create(year, name))

    def _rename_module_group(self, group) -> None:
        name, accepted = QInputDialog.getText(self, "Rename Group", "Group name:", text=group.name)
        if accepted:
            self._group_change(lambda: self.module_groups.rename(group.id, name))

    def _delete_module_group(self, group) -> None:
        if QMessageBox.question(
            self, "Delete Group", f'Delete "{group.name}"? Modules return to Ungrouped. '
            "Modules, PDFs and tracking data will not be deleted.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        ) == QMessageBox.StandardButton.Yes:
            self._group_change(lambda: self.module_groups.delete(group.id))

    def _order_key(self, year):
        return "ui/v1/home/order/" + year.casefold().encode().hex()

    def _ordered_modules(self, year):
        names = [s.module.module_name for s in self.snapshot.modules if s.module.year_name == year]
        saved = self.preferences.settings.value(self._order_key(year), [], type=list)
        rank = {name: i for i, name in enumerate(saved)}
        return sorted(names, key=lambda name: (rank.get(name, len(rank)), name.casefold()))

    def _drop_module(self, module, area, before):
        if module not in {s.module for s in self.snapshot.modules} or module == before:
            return
        year = area.year
        group_id = area.group_id
        order = self._ordered_modules(year)
        name = module.module_name
        if year == module.year_name:
            order.remove(name)
            try:
                self.module_groups.assign(module, group_id)
            except ModuleGroupError as error:
                QMessageBox.warning(self, "Module organisation", str(error))
                return
        else:
            groups, assignments = self.module_groups.snapshot()
            # A year heading keeps a matching group. Dropping on an explicit
            # group or Ungrouped instead honours that choice.
            if area.year_target or not any(g.year_key == year.casefold() for g in groups):
                current = assignments.get((module.year_name.casefold(), name.casefold()))
                old = next((g for g in groups if g.id == current), None)
                group_id = next((g.id for g in groups if old and g.year_key == year.casefold()
                                 and g.name.casefold() == old.name.casefold()), None)
                before = None
            group_name = next((g.name for g in groups if g.id == group_id), "Ungrouped")
            conflict = name.casefold() in {n.casefold() for n in order}
            while True:
                if conflict:
                    name, ok = QInputDialog.getText(self, "Rename incoming module",
                        f"A module or saved data already exists in {year}. Choose another name.", text=name)
                    if not ok:
                        return
                answer = QMessageBox.question(self, "Move module",
                    f"Move {module.year_name} / {module.module_name} and all its files to "
                    f"{year} / {name}?\n\nGroup: {group_name}",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel)
                if answer != QMessageBox.StandardButton.Yes:
                    return
                try:
                    self.library_service.move_module(module, LibraryModule(year, name), group_id)
                    break
                except DestinationConflictError:
                    conflict = True
                except LibraryError as error:
                    QMessageBox.warning(self, "Move module", str(error))
                    return
            previous = self._ordered_modules(module.year_name)
            previous.remove(module.module_name)
            self.preferences.settings.setValue(self._order_key(module.year_name), previous)
        index = order.index(before.module_name) if before else len(order)
        order.insert(index, name)
        self.preferences.settings.setValue(self._order_key(year), order)
        QTimer.singleShot(0, self, self.refresh if year != module.year_name else self._populate_module_cards)

    def _assign_module_group(self, module, group_id) -> None:
        # Accept only identities represented by the current Home snapshot.
        if module not in {summary.module for summary in self.snapshot.modules}:
            return
        self._group_change(lambda: self.module_groups.assign(module, group_id))

    def _group_change(self, operation) -> None:
        try:
            operation()
        except ModuleGroupError as error:
            QMessageBox.warning(self, "Module organisation", str(error))
            return
        # Complete drag/drop or button callbacks before retiring their widgets.
        QTimer.singleShot(0, self, self._populate_module_cards)

    def _setup_item(self, item, column):
        self._edit_question_set(item.data(0, Qt.ItemDataRole.UserRole))

    def _populate_needs_setup(self) -> None:
        self.needs_setup_tree.clear()
        for setup_item in self.snapshot.needs_setup:
            question_set = setup_item.question_set
            kind = question_set.kind.value.replace("_", " ").title()
            status = f"{kind} — {'Missing' if setup_item.is_missing else 'Needs setup'}"
            item = QTreeWidgetItem(
                [
                    setup_item.module.year_name,
                    setup_item.module.module_name,
                    question_set.display_name,
                    status,
                    "",
                ]
            )
            item.setData(0, Qt.ItemDataRole.UserRole, question_set.id)
            for column in range(4):
                item.setToolTip(column, item.text(column))
            self.needs_setup_tree.addTopLevelItem(item)
            button = QPushButton("Set Up")
            button.setObjectName(f"setupQuestionSet-{question_set.id}")
            button.setProperty("questionSetId", question_set.id)
            button.clicked.connect(
                lambda checked=False, question_set_id=question_set.id: (
                    self._edit_question_set(question_set_id)
                )
            )
            self.needs_setup_tree.setItemWidget(item, 4, button)
        # Keep setup reachable at the dock's narrowest width.
        header = self.needs_setup_tree.header()
        header.moveSection(header.visualIndex(4), 0)
        header.moveSection(header.visualIndex(2), 1)
        self.needs_setup_tree.setColumnWidth(4, 78)
        self.needs_setup_tree.resizeColumnToContents(0)
        self.needs_setup_tree.resizeColumnToContents(1)
        self.needs_setup_tree.resizeColumnToContents(2)
        self.needs_setup_tree.resizeColumnToContents(3)

    def _populate_question_sets(self, selected_id: str | None) -> None:
        self.question_set_list.clear()
        selected_item: QListWidgetItem | None = None
        for question_set in self.service.list_question_sets():
            module = self.library_service.module_for_question_set(question_set.id)
            context = (
                f"{module.year_name} / {module.module_name} / "
                if module is not None
                else ""
            )
            state = (
                "Needs setup"
                if question_set.setup_state is SetupState.NEEDS_SETUP
                else "Ready"
            )
            kind = question_set.kind.value.replace("_", " ").title()
            main_files = self.library_service.files_for_question_set(
                question_set.id, FileRole.MAIN
            )
            missing = (
                " — Missing"
                if main_files
                and main_files[0].availability is FileAvailability.MISSING
                else ""
            )
            item = QListWidgetItem(
                f"{context}{question_set.display_name} — {kind} — {state}{missing}"
            )
            item.setData(Qt.ItemDataRole.UserRole, question_set.id)
            item.setToolTip(item.text())
            self.question_set_list.addItem(item)
            if question_set.id == selected_id:
                selected_item = item
        if selected_item is not None:
            self.question_set_list.setCurrentItem(selected_item)
        elif self.question_set_list.count():
            self.question_set_list.setCurrentRow(0)
        enabled = self.question_set_list.count() > 0
        self.open_button.setEnabled(enabled)
        self.marking_button.setEnabled(enabled and self.open_marking is not None)

    def _browser_selection_changed(
        self, current: QTreeWidgetItem | None, previous: QTreeWidgetItem | None
    ) -> None:
        del current, previous
        managed_file = self._selected_managed_file()
        question_set = self._question_set_for_file(managed_file)
        self.quick_tracker_button.setEnabled(
            question_set is not None
            and question_set.setup_state is SetupState.READY
            and self.open_tracker is not None
        )
        self.quick_setup_button.setEnabled(question_set is not None)
        self.references_button.setEnabled(question_set is not None)
        self.quick_marking_button.setEnabled(
            managed_file is not None
            and (
                (question_set is not None and self.open_marking is not None)
                or (question_set is None and self.open_file_marking is not None)
            )
        )
        self.quick_replace_button.setEnabled(managed_file is not None)
        if managed_file is None:
            self.selected_file_label.setToolTip("")
            self.selected_file_label.setText("Select a managed PDF")
            return
        status = (
            "Missing"
            if managed_file.availability is FileAvailability.MISSING
            else "Present"
        )
        self.selected_file_label.setText(f"{managed_file.relative_path.name} — {status}")
        self.selected_file_label.setToolTip(managed_file.relative_path.as_posix())
        self.quick_setup_button.setText(
            "Set Up"
            if question_set is not None
            and question_set.setup_state is SetupState.NEEDS_SETUP
            else "Edit Questions"
        )

    def _open_browser_file_tracker(self) -> None:
        question_set = self._question_set_for_file(self._selected_managed_file())
        if (
            question_set is not None
            and question_set.setup_state is SetupState.READY
            and self.open_tracker is not None
        ):
            self.open_tracker(question_set.id)

    def _open_browser_file_marking(self, file_id: str | None = None) -> None:
        managed_file = (
            self.library_service.get_file(file_id)
            if file_id is not None
            else self._selected_managed_file()
        )
        if managed_file is None:
            return
        question_set = self._question_set_for_file(managed_file)
        if question_set is not None and self.open_marking is not None:
            self.open_marking(question_set.id)
        elif self.open_file_marking is not None:
            self.open_file_marking(managed_file.id)

    def _edit_browser_question_set(self) -> None:
        question_set = self._question_set_for_file(self._selected_managed_file())
        if question_set is not None:
            self._edit_question_set(question_set.id)

    def _manage_references(self) -> None:
        question_set = self._question_set_for_file(self._selected_managed_file())
        if question_set is not None:
            ReferenceDialog(self.library_service, question_set.id, self).exec()
            self.links_changed.emit()

    def _drop_solution(self, solution_id, main_id):
        sheets = self.library_service.question_sets_for_file(main_id, FileRole.MAIN)
        if len(sheets) != 1:
            return
        sheet = sheets[0]
        links = SolutionLinks(self.library_service)
        if solution_id in links.links.get(sheet.id, ()):
            return
        multiple = bool(links.links.get(sheet.id) or solution_id in links.used)
        prompt = f"Link {links.solutions[solution_id].relative_path.name} to {sheet.display_name}?"
        if multiple:
            prompt += "\nThis adds another link and keeps all existing links."
        if QMessageBox.question(self, "Link solution", prompt, QMessageBox.StandardButton.Yes |
                                QMessageBox.StandardButton.Cancel, QMessageBox.StandardButton.Cancel
                                ) == QMessageBox.StandardButton.Yes:
            try:
                links.apply([(sheet.id, solution_id)], allow_multiple=multiple)
            except LibraryError as error:
                QMessageBox.warning(self, "Link solution", str(error))
                return
            self.links_changed.emit()

    def _refresh_and_suggest(self):
        self.refresh()
        self.link_pdfs(suggestions_only=True)

    def link_pdfs(self, *, suggestions_only=False, imported=None):
        links = SolutionLinks(self.library_service)
        proposed = None
        if suggestions_only:
            proposed = {s: f for s, f in links.suggestions.items()
                        if imported is None or f in imported or links.main[s].id in imported}
            if not proposed:
                return
        dialog = LinkPdfsDialog(links, self.window(), proposed=proposed)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.links_changed.emit()
        dialog.deleteLater()

    def _replace_browser_file(self) -> None:
        managed_file = self._selected_managed_file()
        if managed_file is None:
            return
        filename, _ = QFileDialog.getOpenFileName(
            self, "Replace managed PDF", "", "PDF files (*.pdf)"
        )
        if not filename:
            return
        try:
            if not confirm_pdf_replacement(self, self.library_service, managed_file.id):
                return
            self.library_service.replace_file(managed_file.id, Path(filename))
        except LibraryError as error:
            QMessageBox.warning(self, "Replace PDF", str(error))
            return
        self.refresh()

    def _open_import_dialog(self, document_type: DocumentType) -> None:
        dialog = ImportPdfDialog(self.library_service, document_type, self)
        accepted = dialog.exec() == QDialog.DialogCode.Accepted
        if accepted or dialog.imported_files:
            self.refresh()
            self.link_pdfs(suggestions_only=True, imported={file.id for file in dialog.imported_files})

    def _create_year(self) -> None:
        name, accepted = QInputDialog.getText(self, "Create Year", "Year name")
        if not accepted:
            return
        try:
            self.library_service.create_year(name)
        except LibraryError as error:
            QMessageBox.warning(self, "Create Year", str(error))
            return
        self.refresh()

    def _create_module(self) -> None:
        if not self.snapshot.years:
            QMessageBox.warning(self, "Create Module", "Create a Year first.")
            return
        year, accepted = QInputDialog.getItem(
            self,
            "Create Module",
            "Year",
            self.snapshot.years,
            editable=False,
        )
        if not accepted:
            return
        name, accepted = QInputDialog.getText(
            self, "Create Module", "Module name"
        )
        if not accepted:
            return
        try:
            self.library_service.create_module(year, name)
        except LibraryError as error:
            QMessageBox.warning(self, "Create Module", str(error))
            return
        self.refresh()

    def _edit_question_set(self, question_set_id: str) -> None:
        editor = QuestionEditorDialog(self.service, question_set_id, self, library_service=self.library_service)
        editor.exec()
        editor.deleteLater()
        self.refresh()
        self.structure_changed.emit()

    def _open_item(self, item: QListWidgetItem) -> None:
        self.question_set_list.setCurrentItem(item)
        self.open_selected_question_set()

    def _selected_question_set_id(self) -> str | None:
        item = self.question_set_list.currentItem()
        if item is None:
            return None
        return str(item.data(Qt.ItemDataRole.UserRole))

    def _selected_managed_file(self) -> ManagedFile | None:
        file_id = self.library_browser.selected_file_id()
        return self.library_service.get_file(file_id) if file_id is not None else None

    def _question_set_for_file(
        self, managed_file: ManagedFile | None
    ) -> QuestionSet | None:
        if managed_file is None:
            return None
        question_sets = self.library_service.question_sets_for_file(
            managed_file.id, FileRole.MAIN
        )
        return question_sets[0] if question_sets else None
