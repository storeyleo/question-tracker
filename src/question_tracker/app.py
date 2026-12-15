from __future__ import annotations

import sys
import json
from collections.abc import Sequence

from pathlib import Path

from PySide6.QtCore import QCoreApplication, QEvent, Qt
from PySide6.QtGui import QAction, QUndoStack
from PySide6.QtWidgets import QDockWidget, QApplication, QFileDialog, QMainWindow, QMessageBox, QPushButton

from question_tracker.application.library_service import LibraryService
from question_tracker.application.backup_service import BackupError, BackupService, RecoveryError
from question_tracker.application.tracking_service import TrackingService
from question_tracker.application.review_service import ReviewFilter, ReviewService
from question_tracker.paths import ApplicationPaths
from question_tracker.persistence.database import Database
from question_tracker.ui.backup_dialog import BackupDialog
from question_tracker.ui.home import HomeScreen
from question_tracker.ui.shell import NavigationBar
from question_tracker.domain.tracking import SetupState
from question_tracker.ui.review import ReviewScreen, ReviewView
from question_tracker.ui.marking import MarkingWorkspace
from question_tracker.ui.tracker import TrackerScreen
from question_tracker.ui.preferences import UiPreferences
from question_tracker.ui.navigation import Destination, NavigationHistory


class MainWindow(QMainWindow):
    """Shared navigation and library tools for the active workspace."""

    def __init__(
        self,
        paths: ApplicationPaths,
        tracking_service: TrackingService,
        library_service: LibraryService | None = None,
        *, preferences: UiPreferences | None = None,
    ) -> None:
        super().__init__()
        self.preferences = preferences or UiPreferences()
        self.expanded_home_roots: set[tuple[str, ...]] = set()
        self.history = NavigationHistory()
        self._restoring_history = False
        self.paths = paths
        self.tracking_service = tracking_service
        self.library_service = library_service or LibraryService(
            tracking_service.database, paths.managed_library_root
        )
        self.undo_stack = QUndoStack(self)
        # QObject emits destroyed before deleting its children. The stack was
        # created before the screens and can therefore be deleted first; its
        # destructor clears commands and emits indexChanged. Do not refresh
        # still-alive screen children from those teardown notifications.
        self.destroyed.connect(
            lambda _=None, stack=self.undo_stack: stack.blockSignals(True)
        )
        self.setWindowTitle("Question Tracker")
        self.resize(1200, 750)
        self.backups = BackupService(paths)
        self.bar = NavigationBar(self)
        self.setMenuWidget(self.bar)
        buttons = self.bar.buttons
        buttons["Back"].clicked.connect(lambda: self.navigate(-1))
        buttons["Forward"].clicked.connect(lambda: self.navigate(1))
        buttons["Home"].clicked.connect(self.show_home)
        buttons["Tracker"].clicked.connect(self._resume_tracker)
        buttons["Marking"].clicked.connect(self._resume_marking)
        buttons["Review"].clicked.connect(lambda: self.show_review())
        self.library_dock = QDockWidget("Managed library", self)
        self.library_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.library_dock.setMinimumWidth(300)
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.library_dock)
        self.library_dock.hide()
        self.file_menu = self.bar.menus.addMenu("&File")
        edit = self.bar.menus.addMenu("&Edit")
        view = self.bar.menus.addMenu("&View")
        self.tools_menu = self.bar.menus.addMenu("&Tools")
        self.undo_action = self.undo_stack.createUndoAction(self, "Undo")
        self.redo_action = self.undo_stack.createRedoAction(self, "Redo")
        edit.addActions([self.undo_action, self.redo_action])
        for name, action in (("Undo", self.undo_action), ("Redo", self.redo_action)):
            button = buttons[name]
            button.clicked.connect(action.trigger)
            action.enabledChanged.connect(button.setEnabled)
        self.undo_stack.canUndoChanged.connect(self._update_edit_menu)
        self.undo_stack.canRedoChanged.connect(self._update_edit_menu)
        edit.aboutToShow.connect(self._update_edit_menu)
        view.addAction(self.library_dock.toggleViewAction())
        self.library_dock.visibilityChanged.connect(self._dock_visibility_changed)
        view.addSeparator()
        self.zoom_in = view.addAction("Zoom in")
        self.zoom_out = view.addAction("Zoom out")
        self.appearance = view.addAction("Tracker appearance…")
        for action, name in ((self.zoom_in, "zoom_in_button"), (self.zoom_out, "zoom_out_button"),
                             (self.appearance, "appearance_button")):
            action.triggered.connect(lambda checked=False, n=name: self._tracker_control(n))
        view.aboutToShow.connect(self._update_view_menu)
        view.addSeparator()
        self.dark_action = view.addAction("Dark mode")
        self.dark_action.setCheckable(True)
        self.dark_action.setChecked(self.preferences.settings.value("ui/v1/dark", False, type=bool))
        self.bar.apply_theme(self.dark_action.isChecked())
        self.dark_action.toggled.connect(self._theme_changed)
        self.export_database_action = QAction("Export database…", self)
        self.export_bundle_action = QAction("Export portable bundle…", self)
        self.import_bundle_action = QAction("Import portable bundle…", self)
        self.export_database_action.triggered.connect(lambda: self._export_data(False))
        self.export_bundle_action.triggered.connect(lambda: self._export_data(True))
        self.import_bundle_action.triggered.connect(self._import_bundle)
        self._install_home()
        self.show_home()
        self.library_dock.show()
        width = self.preferences.settings.value("ui/v1/libraryWidth", 340, type=int)
        self.resizeDocks([self.library_dock], [max(300, min(width, self.width() - 320))],
                         Qt.Orientation.Horizontal)

    def _theme_changed(self, dark):
        self.preferences.settings.setValue("ui/v1/dark", dark)
        self.bar.apply_theme(dark)

    def _update_edit_menu(self):
        active = self.history.current.screen in ("tracker", "marking", "file_marking")
        self.undo_action.setEnabled(active and self.undo_stack.canUndo())
        self.redo_action.setEnabled(active and self.undo_stack.canRedo())

    def _tracker_control(self, name):
        widget = self.centralWidget()
        if isinstance(widget, TrackerScreen):
            getattr(widget, name).click()

    def _update_view_menu(self):
        widget = self.centralWidget()
        active = isinstance(widget, TrackerScreen)
        self.appearance.setEnabled(active)
        self.zoom_in.setEnabled(active and widget.zoom_in_button.isEnabled())
        self.zoom_out.setEnabled(active and widget.zoom_out_button.isEnabled())
        percent = f" ({widget.zoom_percent}%)" if active else ""
        self.zoom_in.setText("Tracker zoom in" + percent)
        self.zoom_out.setText("Tracker zoom out" + percent)

    def _install_home(self):
        self.home = HomeScreen(
            self.tracking_service, self.paths, self, open_tracker=self.show_tracker,
            open_marking=self.show_marking, open_file_marking=self.show_file_in_marking,
            library_service=self.library_service, preferences=self.preferences,
            expanded_roots=self.expanded_home_roots,
        )
        self.library_dock.setWidget(self.home.library_tabs)
        self.home.library_tabs.show()
        self.home.library_requested.connect(self._show_library)
        self.home.structure_changed.connect(self._structure_changed)
        self.tools_menu.clear()
        self.sheet_action = self.tools_menu.addAction("Browse and reorder sheets…")
        self.sheet_action.triggered.connect(self._show_sheet_browser)
        self.tools_menu.addSeparator()
        self.tools_menu.addAction("Needs setup", lambda: self._show_library(1))
        self.tools_menu.addAction("All question sets", lambda: self._show_library(2))
        self.tools_menu.addAction(self.home.marking_action)
        self.tools_menu.addSeparator()
        self.tools_menu.addAction(self.home.create_group_action)
        self.tools_menu.addAction("Link PDFs…", lambda: self.home.link_pdfs())
        self.home.links_changed.connect(self._links_changed)
        self.tools_menu.addAction(self.home.refresh_action)
        data_menu = self.file_menu
        data_menu.clear()
        data_menu.addActions([self.home.create_year_action, self.home.create_module_action])
        imports = data_menu.addMenu("Import PDF")
        imports.addActions(list(self.home.import_actions.values()))
        data_menu.addAction("Managed library", lambda: self._show_library(0))
        data_menu.addSeparator()
        self.backup_action = data_menu.addAction("Backups and transfer…")
        self.backup_action.triggered.connect(self._show_backups)
        self.change_library_action = data_menu.addAction("Change managed library…")
        self.change_library_action.triggered.connect(self._change_managed_library)

    def _show_sheet_browser(self):
        widget = self.centralWidget()
        if isinstance(widget, TrackerScreen):
            widget.show_sheet_browser()

    def _links_changed(self):
        screen = self.centralWidget()
        if isinstance(screen, TrackerScreen):
            screen.refresh_current()
        elif isinstance(screen, MarkingWorkspace):
            screen.refresh_links()

    def _show_library(self, index):
        self.library_dock.show()
        self.home.library_tabs.setCurrentIndex(index)
        self.library_dock.raise_()

    def _save_library_width(self):
        if self.library_dock.width() >= 300:
            self.preferences.settings.setValue("ui/v1/libraryWidth", self.library_dock.width())

    def _dock_visibility_changed(self, visible):
        if not visible and self.library_dock.isHidden():
            self._save_library_width()
        # The PDF panes may shrink independently. Keep room for the workspace
        # controls when the user drags the dock divider across the main window.
        if isinstance(self.centralWidget(), MarkingWorkspace):
            self.centralWidget().setMinimumWidth(400 if visible else 0)
        if visible and self.centralWidget() is not self.home:
            self.home.refresh()

    def _structure_changed(self):
        self.undo_stack.clear()
        if self.centralWidget() is not self.home:
            self.show_home()

    def _release_home(self):
        self.library_dock.hide()
        if self.centralWidget() is self.home:
            self.takeCentralWidget()
        self.home.library_tabs.setParent(self.home)
        self.home.hide()
        self.home.deleteLater()

    def _reset_navigation(self):
        self.history = NavigationHistory()
        self.expanded_home_roots.clear()
        self.preferences.settings.remove("ui/v1/resume")
        self._install_home()
        self.show_home()

    def _remember(self):
        widget = self.centralWidget()
        if isinstance(widget, TrackerScreen):
            key = "tracker"
            state = [widget.current_question_set_id, widget.selected_question_id]
        elif isinstance(widget, MarkingWorkspace):
            key = "marking"
            state = [widget.active_question_set_id, widget.selected_question_id,
                     *widget.document_ids]
        else:
            return
        if any(state):
            self.preferences.settings.setValue("ui/v1/resume/" + key, json.dumps(state))

    def _last_state(self, name, size):
        raw = self.preferences.settings.value("ui/v1/resume/" + name, "[]")
        try:
            state = json.loads(raw)
        except (ValueError, TypeError):
            state = None
        if not isinstance(state, list) or len(state) != size or not all(
            value is None or isinstance(value, str) for value in state
        ):
            return [None] * size
        ready = {s.id for s in self.tracking_service.list_question_sets() if s.setup_state is SetupState.READY}
        if state[0] not in ready:
            state[:2] = [None, None]
        return state

    def _resume_tracker(self):
        if isinstance(self.centralWidget(), TrackerScreen):
            self.bar.update_history(self.history)
            return
        set_id, question = self._last_state("tracker", 2)
        if set_id:
            self.show_tracker(set_id, question)
        else:
            self.show_home()
            if not self.home.module_cards:
                self._show_library(2)

    def _resume_marking(self):
        if isinstance(self.centralWidget(), MarkingWorkspace):
            self.bar.update_history(self.history)
            return
        set_id, question, left, right = self._last_state("marking", 4)
        self.show_marking(set_id, question, (left, right))

    def closeEvent(self, event):
        if self.library_dock.isVisible():
            self._save_library_width()
        self._remember()
        super().closeEvent(event)

    def _change_managed_library(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Change managed library", str(self.paths.managed_library_root),
            QFileDialog.Option.ShowDirsOnly,
        )
        if not selected:
            return
        root = Path(selected).resolve()
        if root == self.paths.managed_library_root.resolve():
            return
        answer = QMessageBox.question(
            self, "Change managed library",
            f"Switch the managed library to {root}?\n\n"
            "Tracking data will stay in this database. "
            "Files absent from the selected folder will appear as missing.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        paths = ApplicationPaths(self.paths.data_dir, root)
        paths.ensure_created()
        self._release_home()
        self.paths = paths
        self.preferences.save_managed_library_root(str(root))
        self.undo_stack.clear()
        self.library_service = LibraryService(self.tracking_service.database, root)
        self._reset_navigation()

    def _capture_destination(self) -> None:
        current = self.history.current
        widget = self.centralWidget()
        if current is None:
            return
        self._remember()
        if isinstance(widget, TrackerScreen):
            current = Destination("tracker", (widget.current_question_set_id, widget.selected_question_id), current.on_back)
        elif isinstance(widget, ReviewScreen):
            current = Destination("review", widget.destination_args())
        elif isinstance(widget, MarkingWorkspace):
            current = Destination(
                "marking", (widget.active_question_set_id, widget.selected_question_id,
                            widget.document_ids, widget.side_by_side),
                current.on_back,
            )
        self.history.replace_current(current)

    def _visit(self, destination: Destination) -> None:
        # Explicit Home/Back-to-Review actions remain ordinary destinations.
        # Both the toolbar arrows and the mouse buttons move the history cursor.
        if not self._restoring_history:
            self._capture_destination()
            self.history.visit(destination)
        self.bar.update_history(self.history)
        self.sheet_action.setVisible(destination.screen == "tracker")
        if self.centralWidget() is self.home and destination.screen != "home":
            self.takeCentralWidget()
            self.home.setParent(self)
            self.home.hide()
        self._update_edit_menu()

    def navigate(self, offset: int) -> None:
        self._capture_destination()
        destination = self.history.move(offset)
        if destination is None:
            return
        self._restoring_history = True
        try:
            opener = {
                "home": self.show_home, "review": self.show_review,
                "tracker": self.show_tracker, "marking": self.show_marking,
                "file_marking": self.show_file_in_marking,
            }[destination.screen]
            kwargs = {"on_back": destination.on_back} if destination.screen in ("tracker", "marking") else {}
            opener(*destination.args, **kwargs)
        finally:
            self._restoring_history = False

    def mouseReleaseEvent(self, event) -> None:
        # Qt propagates ignored mouse events up to the window. A child that
        # accepts the event keeps it, so embedded controls get first refusal.
        if event.button() in (Qt.MouseButton.BackButton, Qt.MouseButton.ForwardButton):
            self.navigate(-1 if event.button() == Qt.MouseButton.BackButton else 1)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _show_backups(self) -> None:
        dialog = BackupDialog(self.paths, self.export_database_action, self.export_bundle_action,
                              self.import_bundle_action, self)
        dialog.exec()
        operation = dialog.operation
        dialog.deleteLater()
        # Finish the chooser before an import can release and rebuild the workspace.
        if operation is not None:
            operation.trigger()

    def _export_data(self, portable: bool) -> None:
        title = "Export Portable Bundle" if portable else "Export Database"
        filename, _ = QFileDialog.getSaveFileName(
            self, title, "", "ZIP bundles (*.zip)" if portable else "SQLite database (*.sqlite3)",
        )
        if not filename:
            return
        try:
            operation = self.backups.export_bundle if portable else self.backups.export_database
            operation(Path(filename))
        except BackupError as error:
            QMessageBox.warning(self, title, str(error))
            return
        QMessageBox.information(self, title, f"Export saved to\n{filename}")

    def _import_bundle(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(self, "Import Portable Bundle", "", "ZIP bundles (*.zip)")
        if not filename:
            return
        released = False
        try:
            with self.backups.prepare_import(Path(filename)) as staging:
                if QMessageBox.question(
                    self, "Replace local library?",
                    f"Import {Path(filename).name}?\n\n"
                    "This will replace the current Question Tracker database and managed files. "
                    "The automatic safety copy includes the database only. "
                    "Export a portable bundle first to keep a copy of your PDFs.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                    QMessageBox.StandardButton.Cancel,
                ) != QMessageBox.StandardButton.Yes:
                    return
                # Import is a whole-library replacement; no old screen/undo command may survive.
                self._release_home()
                widget = self.takeCentralWidget()
                if widget is not None:
                    widget.deleteLater()
                QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                self.undo_stack.clear()
                released = True
                self.backups.replace_from_staging(staging)
        except BackupError as error:
            QMessageBox.warning(self, "Import Portable Bundle", str(error))
            if isinstance(error, RecoveryError):
                self.close()
                return
            if released:
                self._reopen_home()
            return
        self._reopen_home()
        QMessageBox.information(self, "Import Portable Bundle", "Import completed.")

    def _reopen_home(self) -> None:
        database = Database(self.paths.database_path)
        self.tracking_service = TrackingService(database)
        self.library_service = LibraryService(database, self.paths.managed_library_root)
        self._reset_navigation()

    def show_home(self) -> None:
        self._visit(Destination("home"))
        if self.centralWidget() is not self.home:
            if self.centralWidget() is not None:
                self.home.refresh()
            self.setCentralWidget(self.home)
            self.home.show()
        else:
            self.home.refresh()

    def show_review(self, module=None, filter=ReviewFilter.REATTEMPT, view=ReviewView()) -> None:
        self._visit(Destination("review", (module, filter, view)))
        self.setCentralWidget(ReviewScreen(
            ReviewService(self.tracking_service.database),
            initial_module=module, initial_filter=filter, view=view, parent=self,
            open_tracker=lambda item, args: self.show_tracker(
                item.question_set.id, item.question.id, on_back=lambda: self.show_review(*args),
            ),
            open_marking=lambda item, args: self.show_marking(
                item.question_set.id, item.question.id, on_back=lambda: self.show_review(*args),
            ),
        ))

    def show_tracker(self, question_set_id: str, selected_question_id: str | None = None, *, on_back=None) -> None:
        self._visit(Destination("tracker", (question_set_id, selected_question_id), on_back))
        self.setCentralWidget(
            TrackerScreen(
                self.tracking_service,
                self.library_service,
                self.undo_stack,
                on_back=on_back or self.show_home,
                on_open_marking=self.show_marking,
                initial_question_set_id=question_set_id,
                preferences=self.preferences,
                parent=self,
            )
        )
        tracker = self.centralWidget()
        tracker.findChild(QPushButton, "backToHomeButton").setVisible(on_back is not None)
        tracker.show()
        tracker.setFocus(Qt.FocusReason.OtherFocusReason)
        if selected_question_id is not None:
            self.centralWidget().select_question(selected_question_id, reveal=True)
        if on_back is not None:
            self.centralWidget().findChild(QPushButton, "backToHomeButton").setText("Back to Review")

    def show_file_in_marking(self, file_id: str) -> None:
        self._visit(Destination("file_marking", (file_id,)))
        self.setCentralWidget(
            MarkingWorkspace(
                self.tracking_service,
                self.library_service,
                self.undo_stack,
                on_back=self.show_home,
                initial_file_id=file_id,
                parent=self,
            )
        )
        self.centralWidget().setMinimumWidth(400 if self.library_dock.isVisible() else 0)
        self.centralWidget().back_button.hide()

    def show_marking(
        self,
        question_set_id: str | None = None,
        selected_question_id: str | None = None,
        documents: tuple[str | None, str | None] | None = None,
        side_by_side: bool = False,
        *, on_back=None,
    ) -> None:
        self._visit(Destination("marking", (question_set_id, selected_question_id, documents, side_by_side), on_back))
        self.setCentralWidget(
            MarkingWorkspace(
                self.tracking_service,
                self.library_service,
                self.undo_stack,
                on_back=on_back or self.show_home,
                initial_question_set_id=question_set_id,
                initial_question_id=selected_question_id,
                parent=self,
            )
        )
        workspace = self.centralWidget()
        workspace.setMinimumWidth(400 if self.library_dock.isVisible() else 0)
        if documents is not None:
            workspace.restore_documents(documents, side_by_side=side_by_side)
        workspace.back_button.setVisible(on_back is not None)
        if on_back is not None:
            workspace.back_button.setText("Back to Review")


def main(argv: Sequence[str] | None = None) -> int:
    QCoreApplication.setOrganizationName("Question Tracker")
    QCoreApplication.setApplicationName("Question Tracker")

    application = QApplication(list(argv) if argv is not None else sys.argv)
    application.setStyle("Fusion")
    paths = ApplicationPaths.default()
    preferences = UiPreferences()
    paths = ApplicationPaths(
        paths.data_dir,
        Path(preferences.managed_library_root(str(paths.managed_library_root))),
    )
    paths.ensure_created()
    database = Database(paths.database_path)
    database.initialize()
    BackupService(paths).automatic_backup()
    library_service = LibraryService(database, paths.managed_library_root)

    tracking_service = TrackingService(database)
    window = MainWindow(paths, tracking_service, library_service, preferences=preferences)
    window.show()
    return application.exec()
