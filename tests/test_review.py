from datetime import UTC, datetime, timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from question_tracker.app import MainWindow
from question_tracker.application.module_group_service import ModuleGroupService
from question_tracker.application.review_service import ReviewFilter, ReviewOrder, ReviewService
from question_tracker.domain.library import DocumentType, FileRole, LibraryModule
from question_tracker.domain.tracking import AttemptStatus, QuestionSetKind, SetupState, latest_attempt
from question_tracker.ui.marking import MarkingWorkspace
from question_tracker.ui.review import ReviewScreen
from question_tracker.ui.tracker import TrackerScreen


@pytest.fixture
def review_data(tracking_service, library_service, application_paths, pdf_factory):
    library_service.create_year("Year 2")
    library_service.create_module("Year 2", "Algebra")
    sets = []
    for name, kind in (("Sheet", DocumentType.PROBLEM_SHEET), ("Paper", DocumentType.PAST_PAPER), ("Setup", DocumentType.PROBLEM_SHEET)):
        source = pdf_factory(application_paths.data_dir / f"{name}.pdf")
        file = library_service.import_pdf(source, "Year 2", "Algebra", kind)
        sets.append(library_service.question_sets_for_file(file.id, FileRole.MAIN)[0])
    primary, paper, setup = sets
    root = tracking_service.create_question(primary.id, "1")
    first = tracking_service.add_child(root.id, "a")
    branch = tracking_service.add_child(root.id, "b")
    second = tracking_service.add_child(branch.id, "i")
    leaves = [first, second] + [tracking_service.create_question(primary.id, str(i)) for i in range(2, 5)]
    base = datetime(2026, 1, 1, tzinfo=UTC)
    for leaf, status in zip(leaves, (AttemptStatus.PARTIAL, AttemptStatus.INCORRECT, AttemptStatus.NO_START, AttemptStatus.CORRECT)):
        tracking_service.add_attempt(leaf.id, AttemptStatus.INCORRECT, timestamp=base)
        tracking_service.add_attempt(leaf.id, status, timestamp=base + timedelta(days=1), note="Latest note")
    for leaf in leaves:
        tracking_service.toggle_question_bookmark(leaf.id)
    tracking_service.toggle_question_bookmark(root.id)  # Non-leaf is excluded.
    tracking_service.set_question_note(first.id, "Question note")
    tracking_service.finish_question_set_setup(primary.id)
    paper_leaf = tracking_service.create_question(paper.id, "1")
    tracking_service.add_attempt(paper_leaf.id, AttemptStatus.CORRECT)
    tracking_service.finish_question_set_setup(paper.id)
    setup_leaf = tracking_service.create_question(setup.id, "1")
    tracking_service.add_attempt(setup_leaf.id, AttemptStatus.INCORRECT)
    tracking_service.toggle_question_bookmark(setup_leaf.id)
    return primary, leaves, paper, setup


def test_progress_and_filters_use_latest_ready_leaves(tracking_service, review_data):
    primary, leaves, paper, setup = review_data
    summary, = ReviewService(tracking_service.database).snapshot()
    c = summary.counts
    assert summary.module == LibraryModule("Year 2", "Algebra")
    assert (c.total, c.attempted, c.unattempted, c.mastered) == (6, 5, 1, 2)
    assert (c.correct, c.partial, c.incorrect, c.no_start, c.bookmarked) == (2, 1, 1, 1, 5)
    assert summary.needs_setup == 1
    assert [item.question_set.id for item in summary.question_sets] == [primary.id, paper.id]
    for item in summary.question_sets:
        assert item.progress == tracking_service.question_set_progress(item.question_set.id)
    assert not summary.question_sets[0].progress.complete
    assert summary.question_sets[1].progress.complete and summary.question_sets[1].progress.mastered
    queue = summary.review_items()
    assert [item.question.id for item in queue] == [leaf.id for leaf in leaves[:3]]
    assert [item.label for item in queue] == ["1.a", "1.b)i", "2"]
    assert queue[0].question.note == "Question note"
    assert queue[0].latest.note == "Latest note"
    assert [item.question.id for item in summary.review_items(ReviewFilter.BOOKMARKED)] == [leaf.id for leaf in leaves]
    assert summary.review_items("Bookmarked") == summary.review_items(ReviewFilter.BOOKMARKED)
    for filter, leaf in zip((ReviewFilter.PARTIAL, ReviewFilter.INCORRECT, ReviewFilter.NO_START), leaves):
        assert [item.question.id for item in summary.review_items(filter)] == [leaf.id]


def test_reattempts_and_deletion_recompute_membership(tracking_service, review_data):
    _, leaves, _, _ = review_data
    service = ReviewService(tracking_service.database)
    tracking_service.add_attempt(leaves[0].id, AttemptStatus.PARTIAL)
    assert leaves[0].id in {item.question.id for item in service.snapshot()[0].review_items()}
    corrected = tracking_service.add_attempt(leaves[0].id, AttemptStatus.CORRECT)
    summary = service.snapshot()[0]
    assert leaves[0].id not in {item.question.id for item in summary.review_items()}
    assert leaves[0].id in {item.question.id for item in summary.review_items(ReviewFilter.BOOKMARKED)}
    tracking_service.delete_attempt(corrected.id)
    assert leaves[0].id in {item.question.id for item in service.snapshot()[0].review_items()}


def test_latest_ties_match_existing_domain_rule(tracking_service):
    question_set = tracking_service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Tie", setup_state=SetupState.READY)
    question = tracking_service.create_question(question_set.id, "1")
    timestamp = datetime(2026, 1, 1, tzinfo=UTC)
    tracking_service.add_attempt(question.id, AttemptStatus.PARTIAL, timestamp=timestamp)
    tracking_service.add_attempt(question.id, AttemptStatus.CORRECT, timestamp=timestamp)
    expected = latest_attempt(tracking_service.attempts_for_question(question.id))
    item = ReviewService(tracking_service.database).snapshot()[0].items[0]
    assert item.latest == expected
    assert item.attempts == tuple(reversed(tracking_service.attempts_for_question(question.id)))


def test_empty_ready_set_preserves_incomplete_semantics(tracking_service):
    tracking_service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Empty", setup_state=SetupState.READY)
    summary, = ReviewService(tracking_service.database).snapshot()
    assert summary.counts.total == 0
    assert not summary.question_sets[0].progress.complete
    assert not summary.question_sets[0].progress.mastered
    assert summary.review_items() == ()


def test_set_order_and_module_isolation(tracking_service, library_service, application_paths, pdf_factory, review_data):
    primary, _, _, _ = review_data
    library_service.create_module("Year 2", "Analysis")
    for name, module in (("Z Sheet", "Algebra"), ("Other", "Analysis")):
        file = library_service.import_pdf(pdf_factory(application_paths.data_dir / f"{name}.pdf"), "Year 2", module, DocumentType.PROBLEM_SHEET)
        question_set = library_service.question_sets_for_file(file.id, FileRole.MAIN)[0]
        leaf = tracking_service.create_question(question_set.id, "1")
        tracking_service.add_attempt(leaf.id, AttemptStatus.INCORRECT)
        tracking_service.finish_question_set_setup(question_set.id)
        if module == "Algebra":
            library_service.reorder_question_set(question_set.id, 0)
            first_id = question_set.id
    algebra, analysis = ReviewService(tracking_service.database).snapshot()
    assert algebra.question_sets[0].question_set.id == first_id
    assert algebra.review_items()[0].question_set.id == first_id
    assert analysis.counts.total == analysis.counts.incorrect == 1
    assert all(item.module.module_name == "Algebra" for item in algebra.items)


def test_snapshot_batches_queries_not_per_leaf(database, tracking_service, review_data, monkeypatch):
    statements = []
    connect = database.connect
    def traced():
        connection = connect()
        connection.set_trace_callback(statements.append)
        return connection
    monkeypatch.setattr(database, "connect", traced)
    ReviewService(database).snapshot()
    # Sets, questions, attempt histories, and one batch for typed bookmarks.
    assert len([statement for statement in statements if statement.lstrip().upper().startswith("SELECT")]) == 4


@pytest.mark.parametrize("destination", ("tracker", "marking"))
def test_review_navigation_selects_leaf_and_return_refreshes_queue(
    qtbot, tracking_service, library_service, application_paths, review_data, destination,
):
    primary, leaves, _, _ = review_data
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    window.bar.buttons["Review"].click()
    review = window.centralWidget()
    assert isinstance(review, ReviewScreen)
    review.filter_combo.setCurrentIndex(review.filter_combo.findData(ReviewFilter.INCORRECT))
    assert review.review_list.topLevelItemCount() == 1
    if destination == "tracker":
        review.tracker_button.click()
        target = window.centralWidget()
        assert isinstance(target, TrackerScreen)
        assert target.selected_question_id == leaves[1].id
        assert target.current_question_set_id == primary.id
        target.mark_selected(AttemptStatus.CORRECT)
        back = target.findChild(QPushButton, "backToHomeButton")
    else:
        review.marking_button.click()
        target = window.centralWidget()
        assert isinstance(target, MarkingWorkspace)
        assert target.compact_tracker.selected_question_id == leaves[1].id
        assert target.compact_tracker.active_question_set_id == primary.id
        target.compact_tracker.mark_selected(AttemptStatus.CORRECT)
        back = target.findChild(QPushButton, "markingBackButton")
    assert back.text() == "Back to Review"
    back.click()
    updated = window.centralWidget()
    assert isinstance(updated, ReviewScreen)
    assert updated.filter_combo.currentData() == ReviewFilter.INCORRECT
    assert updated.review_list.topLevelItemCount() == 0
    updated.filter_combo.setCurrentIndex(updated.filter_combo.findData(ReviewFilter.BOOKMARKED))
    assert leaves[1].id in {
        updated.review_list.topLevelItem(index).data(0, Qt.ItemDataRole.UserRole).question.id
        for index in range(updated.review_list.topLevelItemCount())
    }


def test_review_scope_and_order_use_latest_results(tracking_service, review_data):
    primary, leaves, paper, _ = review_data
    summary, = ReviewService(tracking_service.database).snapshot()
    assert summary.review_items(ReviewFilter.ALL) == summary.items
    assert [i.question for i in summary.review_items(ReviewFilter.UNATTEMPTED)] == [summary.items[4].question]
    correct = summary.review_items(ReviewFilter.CORRECT, question_set_id=paper.id)
    assert len(correct) == 1 and correct[0].question_set.id == paper.id
    by_status = summary.review_items(ReviewFilter.ALL, question_set_id=primary.id, order=ReviewOrder.STATUS)
    assert [item.question.id for item in by_status] == [leaves[i].id for i in (2, 1, 0, 3, 4)]
    recent = summary.review_items(ReviewFilter.ALL, order=ReviewOrder.RECENT.value)
    assert recent[-1].latest is None
    dates = [i.latest.timestamp for i in recent if i.latest]
    assert dates == sorted(dates, reverse=True)
    assert summary.review_items() == summary.items[:3]


@pytest.fixture
def review_window(qtbot, tracking_service, library_service, application_paths):
    window = MainWindow(application_paths, tracking_service, library_service)
    qtbot.addWidget(window)
    window.show()
    window.show_review()
    return window


def test_review_status_buttons_and_sheet_breakdown(review_data, review_window, qtbot):
    primary, leaves, paper, _ = review_data
    screen = review_window.centralWidget()
    assert screen.distribution.counts.total == 6
    assert "1 excluded" in screen.progress_label.text()
    assert not screen.breakdown.isVisible()
    assert "Latest note" in screen.notes.toPlainText()
    assert "Question note" in screen.notes.toPlainText()
    screen.breakdown_button.click()
    assert screen.breakdown.isVisible()
    assert screen.breakdown.topLevelItemCount() == 2
    screen.breakdown.setCurrentItem(screen.breakdown.topLevelItem(1))
    assert screen.set_combo.currentData() == paper.id
    assert screen.empty_label.isVisible()
    assert not screen.tracker_button.isEnabled() and not screen.marking_button.isEnabled()
    assert not screen.notes.toPlainText()
    screen.status_buttons[ReviewFilter.CORRECT].click()
    assert screen.review_list.topLevelItemCount() == 1
    assert screen.review_list.isVisible()
    screen.set_combo.setCurrentIndex(0)
    assert screen.review_list.topLevelItemCount() == 2
    assert screen.breakdown.currentItem() is None
    screen.status_buttons[ReviewFilter.CORRECT].click()
    assert screen.filter_combo.currentData() == ReviewFilter.ALL
    assert screen.review_list.topLevelItemCount() == 6
    screen.status_buttons[ReviewFilter.UNATTEMPTED].click()
    assert screen.destination_args()[2].question_id == leaves[-1].id
    review_window.library_dock.close()  # Test the full 700px Review layout.
    review_window.resize(700, 550)
    qtbot.waitUntil(lambda: screen.legend_columns == 3)
    assert screen.review_list.width() <= screen.width()
    assert screen.breakdown.columnWidth(0) >= 100
    # Allow six complete legend labels even with the wide Qt fallback font.
    button_width = max(button.sizeHint().width() for button in screen.status_buttons.values())
    review_window.resize(max(1100, 6 * button_width + 80), 730)
    qtbot.waitUntil(lambda: screen.legend_columns == 6)


def test_review_refresh_handles_bookmark_changes(review_data, review_window, tracking_service):
    _, leaves, _, _ = review_data
    screen = review_window.centralWidget()
    marker = tracking_service.create_bookmark_type("Read again")
    tracking_service.set_question_bookmark(leaves[1].id, True, bookmark_type_id=marker.id)
    screen.refresh_button.click()
    screen.filter_combo.setCurrentIndex(screen.filter_combo.findData(f"bookmark:{marker.id}"))
    assert screen.review_list.topLevelItemCount() == 1
    assert "Read again" in screen.review_list.currentItem().text(3)
    tracking_service.rename_bookmark_type(marker.id, "Revise")
    screen.refresh_button.click()
    assert screen.filter_combo.currentText() == "Bookmark: Revise"
    tracking_service.delete_bookmark_type(marker.id)
    screen.refresh_button.click()
    assert screen.filter_combo.currentData() == ReviewFilter.BOOKMARKED
    assert screen.review_list.topLevelItemCount() == 5
    assert screen.destination_args()[2].question_id == leaves[1].id


def test_review_restores_scope_sort_and_selection(review_data, review_window, qtbot):
    primary, leaves, _, _ = review_data
    screen = review_window.centralWidget()
    screen.breakdown_button.click()
    screen.set_combo.setCurrentIndex(screen.set_combo.findData(primary.id))
    screen.order_combo.setCurrentIndex(screen.order_combo.findData(ReviewOrder.STATUS))
    screen.review_list.setCurrentItem(screen.review_list.topLevelItem(1))
    before = screen.destination_args()
    assert before[2].question_id == leaves[1].id
    screen.refresh()
    assert screen.destination_args() == before
    qtbot.keyClick(screen.review_list, Qt.Key.Key_Return)
    assert isinstance(review_window.centralWidget(), TrackerScreen)
    review_window.navigate(-1)
    assert review_window.centralWidget().destination_args() == before
    review_window.navigate(1)
    review_window.centralWidget().findChild(QPushButton, "backToHomeButton").click()
    assert review_window.centralWidget().destination_args() == before


def test_empty_review_and_setup_only_module(review_window, tracking_service):
    screen = review_window.centralWidget()
    assert screen.empty_label.isVisible()
    assert "Import" in screen.empty_label.text()
    assert not screen.filter_combo.isEnabled()
    tracking_service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Pending", setup_state=SetupState.NEEDS_SETUP)
    screen.refresh()
    assert "Needs setup" in screen.empty_label.text()
    assert screen.distribution.counts.total == 0
    assert not screen.breakdown_button.isEnabled()


def test_narrow_review_keeps_attempt_times_and_filter_state(review_data, review_window, qtbot):
    screen = review_window.centralWidget()
    screen.review_list.setCurrentItem(screen.review_list.topLevelItem(1))
    before = screen.destination_args()
    review_window.resize(540, 540)
    qtbot.waitUntil(screen.selected_date.isVisible)
    assert screen.review_list.isColumnHidden(4)
    assert screen.selected_date.text() == screen.review_list.currentItem().text(4)
    qtbot.waitUntil(lambda: screen.review_list.horizontalScrollBar().maximum() == 0)
    assert screen.filter_combo.geometry().bottom() < screen.order_combo.y()
    review_window.resize(1050, 600)
    qtbot.waitUntil(lambda: not screen.review_list.isColumnHidden(4))
    assert screen.selected_date.isHidden()
    assert screen.destination_args() == before


@pytest.fixture
def subject_data(review_data, tracking_service, library_service, application_paths, pdf_factory):
    groups = ModuleGroupService(tracking_service.database)
    physics = groups.create("Year 2", "Physics")
    groups.assign(LibraryModule("Year 2", "Algebra"), physics.id)
    library_service.create_year("Year 3")
    other = groups.create("Year 3", "Physics")
    source = pdf_factory(application_paths.data_dir / "duplicate" / "Sheet.pdf")
    leaves = {}
    for year, name, subject in (
        ("Year 2", "Mechanics", physics), ("Year 2", "Other", None), ("Year 3", "Mechanics", other)
    ):
        library_service.create_module(year, name)
        if subject:
            groups.assign(LibraryModule(year, name), subject.id)
        file = library_service.import_pdf(source, year, name, DocumentType.PROBLEM_SHEET)
        sheet, = library_service.question_sets_for_file(file.id, FileRole.MAIN)
        leaf = tracking_service.create_question(sheet.id, "1")
        tracking_service.add_attempt(leaf.id, AttemptStatus.PARTIAL)
        tracking_service.finish_question_set_setup(sheet.id)
        leaves[year, name] = leaf
    tracking_service.create_question_set(QuestionSetKind.PROBLEM_SHEET, "Unlinked")
    return groups, physics, leaves


def test_review_scope_counts_and_isolation(subject_data, tracking_service):
    scopes = ReviewService(tracking_service.database).review_scopes()
    physics, other = scopes["Subject"]
    year, next_year = scopes["Year"]
    assert (physics.module.year_name, physics.module.group_name) == ("Year 2", "Physics")
    assert (physics.counts.total, physics.counts.attempted, physics.counts.mastered) == (7, 6, 2)
    assert (physics.counts.bookmarked, physics.counts.partial, physics.counts.unattempted) == (5, 2, 1)
    assert (year.counts.total, year.counts.attempted, year.needs_setup) == (8, 7, 1)
    assert [member.module.module_name for member in year.members] == ["Algebra", "Mechanics", "Other"]
    assert other.counts == next_year.counts
    assert other.counts.total == 1
    assert all(item.module.year_name == "Year 3" for item in other.items)
    assert len(physics.review_items(ReviewFilter.BOOKMARKED)) == 5
    assert len(year.review_items(ReviewFilter.PARTIAL)) == 3


@pytest.mark.parametrize("level, destination", [("Subject", "tracker"), ("Year", "marking")])
def test_combined_review_round_trip(subject_data, review_window, level, destination):
    _, _, leaves = subject_data
    target = leaves["Year 2", "Mechanics"]
    screen = review_window.centralWidget()
    screen.scope_combo.setCurrentText(level)
    screen.breakdown_button.click()
    assert screen.breakdown.topLevelItemCount() == (2 if level == "Subject" else 3)
    module = screen.breakdown.topLevelItem(1)
    assert module.text(0) == "Mechanics"
    assert module.text(2) == "1 / 1"
    module.setExpanded(True)
    screen.breakdown.setCurrentItem(module.child(0))
    assert screen.set_combo.currentData() == target.question_set_id
    assert screen.review_list.topLevelItemCount() == 1
    assert screen.review_list.topLevelItem(0).text(0).startswith("Mechanics / ")
    assert screen.distribution.counts.total == (7 if level == "Subject" else 8)
    screen.order_combo.setCurrentIndex(screen.order_combo.findData(ReviewOrder.STATUS))
    before = screen.destination_args()
    assert before[2].question_id == target.id
    getattr(screen, destination + "_button").click()
    assert isinstance(review_window.centralWidget(), TrackerScreen if destination == "tracker" else MarkingWorkspace)
    review_window.navigate(-1)
    restored = review_window.centralWidget()
    assert restored.scope_combo.currentText() == level
    assert restored.destination_args() == before
    assert restored.breakdown.currentItem().parent().text(0) == "Mechanics"


def test_combined_review_follows_group_edits(subject_data, review_window):
    groups, subject, _ = subject_data
    screen = review_window.centralWidget()
    screen.scope_combo.setCurrentText("Subject")
    groups.rename(subject.id, "Applied Physics")
    groups.assign(LibraryModule("Year 2", "Mechanics"), None)
    screen.refresh()
    assert screen.module_combo.currentText() == "Year 2 / Applied Physics"
    assert screen.distribution.counts.total == 6
    groups.delete(subject.id)
    screen.refresh()
    assert screen.scope_combo.currentText() == "Year"
    assert screen.module_combo.currentText() == "Year 2"
    assert screen.distribution.counts.total == 8
    screen.module_combo.setCurrentIndex(1)
    screen.scope_combo.setCurrentText("Subject")
    assert screen.module_combo.currentText() == "Year 3 / Physics"


def test_results_history_and_question_notes(review_data, review_window, tracking_service, qtbot):
    from PySide6.QtGui import QColor
    from question_tracker.ui.tracker import ATTEMPT_STYLES

    _, leaves, _, _ = review_data
    key = leaves[0].id
    tracking_service.set_question_note(key, "Check units\nTry $v^2$")
    newest = tracking_service.add_attempt(
        key, AttemptStatus.NO_START, timestamp=datetime(2026, 1, 3, tzinfo=UTC), note="Needs work"
    )
    screen = review_window.centralWidget()
    screen.refresh()
    table = screen.review_list
    assert table.headerItem().text(2) == "Results"
    assert table.headerItem().text(5) == "Notes"
    row = table.currentItem()
    item = row.data(0, Qt.ItemDataRole.UserRole)
    assert item.latest == newest
    assert [a.status for a in item.attempts] == [
        AttemptStatus.NO_START, AttemptStatus.PARTIAL, AttemptStatus.INCORRECT,
    ]
    assert row.text(5) == "Check units Try $v^2$"
    assert row.toolTip(5) == "Check units\nTry $v^2$"
    assert "Needs work" in screen.notes.toPlainText()
    assert "Needs work" not in row.text(5)
    rect = table.visualRect(table.indexFromItem(row, 2))
    marks = list(table.itemDelegateForColumn(2).markers(rect, 3, table.fontMetrics()))
    assert marks[0].width() == marks[0].height() > marks[1].width() == marks[2].width()
    assert marks[0].right() < marks[1].left() < marks[2].left()
    image = table.viewport().grab().toImage()
    for mark, attempt in zip(marks, item.attempts):
        centre = mark.center() * image.devicePixelRatio()
        assert image.pixelColor(centre) == QColor(ATTEMPT_STYLES[attempt.status].colour)
    review_window.dark_action.toggle()
    qtbot.waitUntil(lambda: screen.notes._ink == screen.notes.palette().text().color())
    assert "Needs work" in screen.notes.toPlainText()
    tracking_service.delete_attempt(newest.id)
    screen.refresh()
    assert table.currentItem().data(0, Qt.ItemDataRole.UserRole).latest.status == AttemptStatus.PARTIAL


def test_review_drag_resize_reorder_restore_and_reset(review_data, review_window, qtbot):
    from PySide6.QtCore import QPoint
    screen = review_window.centralWidget()
    review_window.library_dock.close()
    review_window.resize(1150, 740)
    table = screen.review_list
    header = table.header()
    qtbot.waitUntil(lambda: table.width() > 950)
    assert header.sectionsMovable() and header.isFirstSectionMovable()
    initial = table.columnWidth(0)
    edge = QPoint(header.sectionViewportPosition(0) + initial - 1, header.height() // 2)
    end = edge - QPoint(42, 0)
    qtbot.mousePress(header.viewport(), Qt.MouseButton.LeftButton, pos=edge)
    qtbot.mouseMove(header.viewport(), pos=end)
    qtbot.mouseRelease(header.viewport(), Qt.MouseButton.LeftButton, pos=end)
    width = table.columnWidth(0)
    assert width < initial
    header.moveSection(header.visualIndex(5), 0)
    table.setColumnWidth(2, 190)
    screen.breakdown_button.click()
    screen.breakdown.setColumnWidth(0, 255)
    screen.breakdown.header().moveSection(2, 1)
    before = screen.destination_args()
    screen.refresh()
    review_window.resize(850, 650)
    assert table.columnWidth(0) == width
    assert table.columnWidth(2) == 190
    assert header.visualIndex(5) == 0
    assert screen.destination_args() == before
    review_window.show_review(*before)
    restored = review_window.centralWidget()
    assert restored.review_list.columnWidth(0) == width
    assert restored.review_list.columnWidth(2) == 190
    assert restored.review_list.header().visualIndex(5) == 0
    assert restored.breakdown.columnWidth(0) == 255
    assert restored.breakdown.header().visualIndex(2) == 1
    restored.review_list.reset_columns()
    assert restored.review_list.header().visualIndex(5) == 5
    assert restored.review_list.widths == {}
    assert restored.breakdown.columnWidth(0) == 255
