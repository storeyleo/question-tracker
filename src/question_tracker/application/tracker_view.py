from __future__ import annotations

from dataclasses import dataclass

from question_tracker.application.library_service import LibraryService
from question_tracker.application.tracking_service import TrackingService
from question_tracker.domain.bookmarks import BookmarkType
from question_tracker.domain.library import LibraryModule
from question_tracker.domain.questions import (
    Question,
    question_depth,
    question_subtree_in_display_order,
    visible_question_label,
)
from question_tracker.domain.tracking import (
    Attempt,
    QuestionSet,
    QuestionSetProgress,
    SetupState,
    Topic,
    latest_attempt,
)


@dataclass(frozen=True, slots=True)
class AttemptView:
    attempt: Attempt
    is_latest: bool


@dataclass(frozen=True, slots=True)
class QuestionColumn:
    question: Question
    visible_label: str
    attempts: tuple[AttemptView, ...]
    topic_ids: frozenset[str]
    depth: int = 0
    bookmarks: tuple[BookmarkType, ...] = ()

    @property
    def is_unattempted(self) -> bool:
        return not self.attempts


@dataclass(frozen=True, slots=True)
class TopicSpan:
    topic: Topic
    start_column: int
    end_column: int


@dataclass(frozen=True, slots=True)
class HierarchyHeading:
    question: Question
    visible_label: str
    depth: int
    start_column: int
    end_column: int
    is_leaf: bool


@dataclass(frozen=True, slots=True)
class TrackerSnapshot:
    question_set: QuestionSet
    columns: tuple[QuestionColumn, ...]
    topic_spans: tuple[TopicSpan, ...]
    hierarchy_headings: tuple[HierarchyHeading, ...]
    heading_row_count: int
    attempted_count: int
    progress: QuestionSetProgress

    @property
    def parent_spans(self) -> tuple[HierarchyHeading, ...]:
        """Compatibility view containing only non-leaf hierarchy headings."""
        return tuple(span for span in self.hierarchy_headings if not span.is_leaf)

    @property
    def parent_row_count(self) -> int:
        return self.heading_row_count


@dataclass(frozen=True, slots=True)
class ModuleTrackerSnapshot:
    module: LibraryModule | None
    question_sets: tuple[TrackerSnapshot, ...]

    @property
    def columns(self) -> tuple[QuestionColumn, ...]:
        return tuple(
            column
            for snapshot in self.question_sets
            for column in snapshot.columns
        )

    @property
    def attempted_count(self) -> int:
        return sum(snapshot.attempted_count for snapshot in self.question_sets)


def wrapped_question_rows(snapshot: TrackerSnapshot, capacity: int) -> tuple[range, ...]:
    """Partition visible leaves without splitting a family that fits a row.

    If a root is wider than a row, protect its second-level groups instead.
    The ranges refer to the original columns so filtering and keyboard order
    remain independent of window size.
    """
    capacity = max(1, capacity)
    protected = {}
    for span in snapshot.parent_spans:
        length = span.end_column - span.start_column + 1
        if length <= capacity:
            protected[span.start_column] = max(length, protected.get(span.start_column, 1))

    rows = []
    start = cursor = 0
    while cursor < len(snapshot.columns):
        size = protected.get(cursor, 1)
        if cursor + size - start > capacity:
            rows.append(range(start, cursor))
            start = cursor
        cursor += size
    if cursor > start:
        rows.append(range(start, cursor))
    return tuple(rows)


def adjacent_leaf_id(
    snapshot: TrackerSnapshot, selected_question_id: str | None, offset: int
) -> str | None:
    """Move within one snapshot's visible leaves without wrapping."""
    question_ids = [column.question.id for column in snapshot.columns]
    if not question_ids:
        return None
    if selected_question_id not in question_ids:
        return question_ids[0]
    target = question_ids.index(selected_question_id) + offset
    return question_ids[max(0, min(target, len(question_ids) - 1))]


def build_tracker_snapshot(
    service: TrackingService, question_set_id: str
) -> TrackerSnapshot:
    """Build immutable display data from the tracking application service."""
    question_set = service.get_question_set(question_set_id)
    questions = service.list_questions(question_set_id)
    leaves = service.leaf_questions(question_set_id)
    bookmarks = service.bookmarks_for_sheet(question_set_id)
    columns: list[QuestionColumn] = []

    for question in leaves:
        attempts = service.attempts_for_question(question.id)
        latest = latest_attempt(attempts)
        columns.append(
            QuestionColumn(
                question=question,
                bookmarks=bookmarks.get(question.id, ()),
                visible_label=visible_question_label(question.id, questions),
                attempts=tuple(
                    AttemptView(
                        attempt=attempt,
                        is_latest=latest is not None and attempt.id == latest.id,
                    )
                    for attempt in attempts
                ),
                topic_ids=frozenset(
                    service.topic_ids_for_question(question.id)
                ),
                depth=question_depth(question.id, questions) - 1,
            )
        )

    topic_spans: list[TopicSpan] = []
    for topic in service.list_topics(question_set_id):
        assigned_columns = [
            index
            for index, column in enumerate(columns)
            if topic.id in column.topic_ids
        ]
        if not assigned_columns:
            continue
        run_start = assigned_columns[0]
        previous = run_start
        for index in assigned_columns[1:]:
            if index != previous + 1:
                topic_spans.append(TopicSpan(topic, run_start, previous))
                run_start = index
            previous = index
        topic_spans.append(TopicSpan(topic, run_start, previous))

    leaf_indexes = {question.id: index for index, question in enumerate(leaves)}
    hierarchy_headings: list[HierarchyHeading] = []
    for question in questions:
        depth = question_depth(question.id, questions) - 1
        if depth >= 2:
            continue
        descendant_columns = [
            leaf_indexes[item.id]
            for item in question_subtree_in_display_order(question.id, questions)
            if item.id in leaf_indexes
        ]
        if not descendant_columns:
            continue
        hierarchy_headings.append(
            HierarchyHeading(
                question=question,
                visible_label=visible_question_label(question.id, questions),
                depth=depth,
                start_column=min(descendant_columns),
                end_column=max(descendant_columns),
                is_leaf=question.id in leaf_indexes,
            )
        )
    hierarchy_headings.sort(key=lambda span: (span.depth, span.start_column))

    return TrackerSnapshot(
        question_set=question_set,
        columns=tuple(columns),
        topic_spans=tuple(topic_spans),
        hierarchy_headings=tuple(hierarchy_headings),
        heading_row_count=2 if columns else 0,
        attempted_count=sum(bool(column.attempts) for column in columns),
        progress=service.question_set_progress(question_set_id),
    )


def build_module_tracker_snapshot(
    service: TrackingService,
    library_service: LibraryService,
    question_set_id: str,
) -> ModuleTrackerSnapshot:
    """Build all ready question-set snapshots for the selected module."""
    module = library_service.module_for_question_set(question_set_id)
    if module is None:
        return ModuleTrackerSnapshot(
            module=None,
            question_sets=(build_tracker_snapshot(service, question_set_id),),
        )

    question_sets = tuple(
        item
        for item in library_service.question_sets_for_module(
            module.year_name, module.module_name
        )
        if item.setup_state is SetupState.READY
    )
    return ModuleTrackerSnapshot(
        module=module,
        question_sets=tuple(
            build_tracker_snapshot(service, item.id) for item in question_sets
        ),
    )
