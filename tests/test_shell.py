from PySide6.QtCore import Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import QMenu

from question_tracker.app import MainWindow
from question_tracker.domain.library import DocumentType
from question_tracker.domain.tracking import AttemptStatus, QuestionSetKind, SetupState
from question_tracker.ui.marking import MarkingWorkspace
from question_tracker.ui.tracker import TrackerScreen


def test_navigation_theme_library_and_history(qtbot, tracking_service, library_service, application_paths):
    library_service.create_year("Year 1")
    library_service.create_module("Year 1", "Methods")
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    home = window.home
    buttons = window.bar.buttons
    assert buttons["Home"].isChecked()
    assert not buttons["Back"].isEnabled()
    assert window.library_dock.isVisible()
    window.library_dock.close()
    buttons["Tracker"].click()
    assert window.centralWidget() is home
    row = home.module_cards["Year 1", "Methods"]
    assert row.text() == "Methods"
    assert row.findChild(QMenu) is not None
    row.click()
    assert window.library_dock.isVisible()
    assert home.library_browser.currentItem() is home.library_browser.folder_item(("Year 1", "Methods"))
    window.dark_action.trigger()
    assert home.library_browser.palette().color(QPalette.ColorRole.Base).lightness() < 60
    buttons["Review"].click()
    assert window.library_dock.isVisible()
    assert buttons["Back"].isEnabled()
    buttons["Back"].click()
    assert window.centralWidget() is home
    assert buttons["Forward"].isEnabled()
    buttons["Forward"].click()
    assert buttons["Review"].isChecked()
    window.close()
    reopened = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(reopened)
    assert reopened.dark_action.isChecked()
    reopened.dark_action.trigger()
    assert reopened.home.palette().color(QPalette.ColorRole.Window).lightness() > 240


def test_resume_workspace_and_menu_commands(qtbot, tracking_service, library_service, application_paths, pdf_factory, tmp_path):
    sheet = tracking_service.create_question_set(
        QuestionSetKind.PROBLEM_SHEET, "Methods", setup_state=SetupState.READY
    )
    questions = [tracking_service.create_question(sheet.id, str(i)) for i in (1, 2)]
    library_service.create_year("Year 1")
    library_service.create_module("Year 1", "Methods")
    solution = library_service.import_pdf(
        pdf_factory(tmp_path / "solutions.pdf"), "Year 1", "Methods", DocumentType.SOLUTION
    )
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    window.show_tracker(sheet.id, questions[1].id)
    tracker = window.centralWidget()
    assert tracker.zoom_in_button.isHidden()
    initial_zoom = tracker.zoom_percent
    window.zoom_in.trigger()
    assert tracker.zoom_percent > initial_zoom
    tracker.mark_selected(AttemptStatus.CORRECT)
    assert window.bar.buttons["Undo"].isEnabled()
    window.bar.buttons["Undo"].click()
    assert not tracking_service.attempts_for_question(questions[1].id)
    assert window.bar.buttons["Redo"].isEnabled()
    window.bar.buttons["Redo"].click()
    assert len(tracking_service.attempts_for_question(questions[1].id)) == 1
    window.bar.buttons["Marking"].click()
    workspace = window.centralWidget()
    assert isinstance(workspace, MarkingWorkspace)
    assert workspace.active_question_set_id is None
    workspace.left_pane.open_managed_file(solution.id)
    window.close()

    reopened = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(reopened)
    reopened.show()
    reopened.bar.buttons["Tracker"].click()
    assert isinstance(reopened.centralWidget(), TrackerScreen)
    assert reopened.centralWidget().selected_question_id == questions[1].id
    reopened.bar.buttons["Marking"].click()
    assert reopened.centralWidget().left_pane.current_file_id == solution.id
    reopened.bar.buttons["Back"].click()
    reopened.bar.buttons["Forward"].click()
    assert reopened.centralWidget().left_pane.current_file_id == solution.id
    reopened.preferences.settings.setValue("ui/v1/resume/tracker", '["missing", null]')
    reopened.bar.buttons["Tracker"].click()
    assert reopened.centralWidget() is reopened.home


def test_narrow_home_keeps_menus_and_long_names_accessible(
    qtbot, tracking_service, library_service, application_paths,
):
    title = "Mathematical methods for physicists and engineers with computational applications"
    library_service.create_year("Year 1")
    library_service.create_module("Year 1", title)
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.resize(540, 550)
    window.show()
    bar = window.bar
    row = window.home.module_cards["Year 1", title]
    qtbot.waitUntil(lambda: row.width() < row.sizeHint().width())
    assert title in row.toolTip()
    assert row.text() == title
    assert window.home.module_scroll.horizontalScrollBar().maximum() == 0
    assert bar.buttons["Tracker"].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    assert bar.buttons["Tracker"].accessibleName() == "Tracker"
    qtbot.waitUntil(lambda: bar.rect().contains(bar.menus.geometry())
                    and bar.menus.width() >= bar.menus.sizeHint().width())
    for action in bar.menus.actions():
        assert bar.menus.rect().contains(bar.menus.actionGeometry(action))
    assert bar.rect().contains(bar.menus.geometry())
    window.dark_action.trigger()
    window.resize(1080, 610)
    qtbot.waitUntil(lambda: bar.width() >= 1000)
    assert bar.buttons["Tracker"].toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly
    centre = (bar.buttons["Home"].x() + bar.buttons["Review"].geometry().right()) / 2
    assert abs(centre - bar.width() / 2) < 3
    assert bar.menus.geometry().right() < bar.buttons["Back"].x()
    assert bar.buttons["Redo"].x() > bar.buttons["Review"].x()
    assert bar.buttons["Home"].isChecked()
    window.dark_action.trigger()


def test_tracker_reflows_around_dock_without_losing_selection(
    qtbot, tracking_service, library_service, application_paths,
):
    sheet = tracking_service.create_question_set(
        QuestionSetKind.PROBLEM_SHEET, "Methods", setup_state=SetupState.READY
    )
    leaves = [tracking_service.create_question(sheet.id, str(i)) for i in range(1, 18)]
    target = leaves[-1].id
    tracking_service.set_question_bookmark(target, True)
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.resize(780, 570)
    window.show()
    window.show_tracker(sheet.id, target)
    screen = window.centralWidget()
    window.library_dock.show()
    qtbot.waitUntil(lambda: screen.title_label.geometry().bottom() < screen.bookmark_filter_combo.y())
    assert screen.selected_question_id == target
    assert screen.rect().contains(screen.toolbar.geometry())
    assert screen.tracker_scroll.horizontalScrollBar().maximum() == 0
    assert "Bookmarked" in screen.bookmark_button.accessibleName()
    window.library_dock.hide()
    window.resize(1080, 640)
    qtbot.waitUntil(lambda: screen.bookmark_button.text() == "★ Bookmarked")
    qtbot.waitUntil(lambda: screen.title_label.geometry().bottom() >= screen.bookmark_filter_combo.y())
    assert screen.selected_question_id == target

def test_library_restores_width_on_startup_only(qtbot, application_paths, tracking_service, library_service):
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    qtbot.waitUntil(window.library_dock.isVisible)
    window.resizeDocks([window.library_dock], [460], Qt.Orientation.Horizontal)
    qtbot.waitUntil(lambda: window.library_dock.width() == 460)
    window.show_review()
    assert window.library_dock.isVisible()
    assert window.library_dock.width() == 460
    window.library_dock.close()
    window.show_home()
    assert window.library_dock.isHidden()
    window.close()
    reopened = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(reopened)
    reopened.show()
    qtbot.waitUntil(lambda: reopened.library_dock.isVisible() and reopened.library_dock.width() == 460)


def test_library_scroll_and_expansion_survive_navigation(qtbot, application_paths, tracking_service, library_service):
    library_service.create_year("Year 1")
    for index in range(10):
        library_service.create_module("Year 1", f"Module {index}")
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    tree = window.home.library_browser
    tree._item_clicked(tree.folder_item(("Year 1",)), 1)
    tree.folder_item(("Year 1", "Module 0")).setExpanded(False)
    bar = tree.verticalScrollBar()
    qtbot.waitUntil(lambda: bar.maximum() > 5)
    bar.setValue(5)
    window.show_review()
    window.show_home()
    assert tree.folder_item(("Year 1",)).isExpanded()
    assert not tree.folder_item(("Year 1", "Module 0")).isExpanded()
    assert tree.folder_item(("Year 1", "Module 1")).isExpanded()
    assert bar.value() == 5
