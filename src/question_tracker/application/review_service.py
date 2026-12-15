"""Current progress and review lists, derived without persistent queue records."""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import PurePosixPath

from question_tracker.application.module_group_service import ModuleGroupService
from question_tracker.domain.library import LibraryModule
from question_tracker.domain.questions import Question, leaf_questions_in_display_order, visible_question_label
from question_tracker.domain.tracking import (
    Attempt, AttemptStatus, QuestionSet, QuestionSetKind, QuestionSetProgress,
    SetupState, calculate_progress,
)
from question_tracker.persistence.database import Database
from question_tracker.persistence.tracking_repository import TrackingRepository
from question_tracker.persistence.bookmark_repository import BookmarkRepository


class ReviewFilter(str, Enum):
    REATTEMPT = "All reattempt-needed"
    ALL = "All questions"
    CORRECT = "Correct"
    PARTIAL = "Partial"
    INCORRECT = "Incorrect"
    NO_START = "No Start"
    UNATTEMPTED = "Unattempted"
    BOOKMARKED = "Bookmarked"


class ReviewOrder(str, Enum):
    SHEET = "Sheet order"
    STATUS = "By status"
    RECENT = "Most recent"


@dataclass(frozen=True, slots=True)
class ProgressCounts:
    total: int = 0
    correct: int = 0
    partial: int = 0
    incorrect: int = 0
    no_start: int = 0
    bookmarked: int = 0

    @property
    def attempted(self) -> int:
        return self.correct + self.partial + self.incorrect + self.no_start

    @property
    def unattempted(self) -> int:
        return self.total - self.attempted

    @property
    def mastered(self) -> int:
        return self.correct


@dataclass(frozen=True, slots=True)
class ReviewItem:
    module: LibraryModule | None
    question_set: QuestionSet
    question: Question
    label: str
    attempts: tuple[Attempt, ...]  # Newest first, matching the domain tie-breakers.
    bookmark_type_ids: frozenset[str] = frozenset()

    @property
    def latest(self) -> Attempt | None:
        return self.attempts[0] if self.attempts else None


@dataclass(frozen=True, slots=True)
class QuestionSetProgressSummary:
    question_set: QuestionSet
    counts: ProgressCounts
    progress: QuestionSetProgress


@dataclass(frozen=True, slots=True)
class ReviewScope:
    year_name: str
    group_id: str | None = None
    # Keep navigation anchored to the group when it is renamed in Home.
    group_name: str = field(default="", compare=False)


@dataclass(frozen=True, slots=True)
class ModuleProgressSummary:
    module: LibraryModule | ReviewScope | None
    counts: ProgressCounts
    question_sets: tuple[QuestionSetProgressSummary, ...]
    needs_setup: int
    items: tuple[ReviewItem, ...]
    members: tuple[ModuleProgressSummary, ...] = ()

    @classmethod
    def combine(cls, scope, modules):
        items = tuple(item for module in modules for item in module.items)
        sheets = tuple(sheet for module in modules for sheet in module.question_sets)
        return cls(scope, _counts(items), sheets, sum(m.needs_setup for m in modules),
                   items, tuple(modules))

    def review_items(
        self,
        filter: ReviewFilter | str = ReviewFilter.REATTEMPT,
        *,
        question_set_id: str | None = None,
        order: ReviewOrder | str = ReviewOrder.SHEET,
    ) -> tuple[ReviewItem, ...]:
        # Qt can return str-enum item data as plain text.
        bookmark = filter.removeprefix("bookmark:") if filter.startswith("bookmark:") else None
        if bookmark is None:
            filter = ReviewFilter(filter)

        def matches(item: ReviewItem) -> bool:
            if question_set_id is not None and item.question_set.id != question_set_id:
                return False
            if bookmark is not None:
                return bookmark in item.bookmark_type_ids
            if filter is ReviewFilter.ALL:
                return True
            if filter is ReviewFilter.BOOKMARKED:
                return item.question.bookmarked
            if item.latest is None:
                return filter is ReviewFilter.UNATTEMPTED
            if filter is ReviewFilter.REATTEMPT:
                return item.latest.status in (AttemptStatus.PARTIAL, AttemptStatus.INCORRECT, AttemptStatus.NO_START)
            return item.latest.status.value == filter.name.lower()

        items = [item for item in self.items if matches(item)]
        # Stable sorts keep the sheet and question order within ties.
        if order == ReviewOrder.STATUS:
            priority = (AttemptStatus.NO_START, AttemptStatus.INCORRECT, AttemptStatus.PARTIAL, AttemptStatus.CORRECT)
            items.sort(key=lambda item: priority.index(item.latest.status) if item.latest else len(priority))
        elif order == ReviewOrder.RECENT:
            items.sort(key=lambda item: (item.latest is not None, item.latest.timestamp if item.latest else None),
                       reverse=True)
        return tuple(items)


def _counts(items: tuple[ReviewItem, ...]) -> ProgressCounts:
    return ProgressCounts(
        total=len(items),
        correct=sum(item.latest is not None and item.latest.status is AttemptStatus.CORRECT for item in items),
        partial=sum(item.latest is not None and item.latest.status is AttemptStatus.PARTIAL for item in items),
        incorrect=sum(item.latest is not None and item.latest.status is AttemptStatus.INCORRECT for item in items),
        no_start=sum(item.latest is not None and item.latest.status is AttemptStatus.NO_START for item in items),
        bookmarked=sum(item.question.bookmarked for item in items),
    )


class ReviewService:
    def __init__(self, database: Database):
        self.database = database

    def list_bookmark_types(self):
        with self.database.read() as connection:
            return BookmarkRepository(connection).types()

    def review_scopes(self) -> dict[str, tuple[ModuleProgressSummary, ...]]:
        """Reuse one set of ready leaves across modules, years and Home groups."""
        modules = self.snapshot()
        groups, assignments = ModuleGroupService(self.database).snapshot()
        years = defaultdict(list)
        subjects = defaultdict(list)
        for summary in modules:
            module = summary.module
            if module is None:
                continue
            year = module.year_name.casefold()
            years[year].append(summary)
            group = assignments.get((year, module.module_name.casefold()))
            if group:
                subjects[group].append(summary)

        return {
            "Module": modules,
            "Subject": tuple(
                ModuleProgressSummary.combine(
                    ReviewScope(subjects[group.id][0].module.year_name, group.id, group.name),
                    subjects[group.id],
                )
                for group in groups if subjects[group.id]
            ),
            "Year": tuple(
                ModuleProgressSummary.combine(ReviewScope(members[0].module.year_name), members)
                for members in years.values()
            ),
        }

    def snapshot(self) -> tuple[ModuleProgressSummary, ...]:
        with self.database.read() as connection:
            connection.execute("BEGIN")  # One consistent read across all batches.
            repository = TrackingRepository(connection)
            sets = repository.review_set_paths()
            questions, attempts = repository.review_questions_and_attempts(tuple(
                item.id for item, _ in sets if item.setup_state is SetupState.READY
            ))
            bookmark_ids = defaultdict(set)
            for row in connection.execute("SELECT question_id, bookmark_type_id FROM question_bookmarks"):
                bookmark_ids[row[0]].add(row[1])
        by_set = defaultdict(list)
        for question in questions:
            by_set[question.question_set_id].append(question)
        histories = defaultdict(list)
        for attempt in attempts:
            histories[attempt.question_id].append(attempt)
        by_module = defaultdict(list)
        for question_set, path in sets:
            parts = PurePosixPath(path).parts if path else ()
            module = LibraryModule(parts[0], parts[1]) if len(parts) >= 2 else None
            by_module[module].append(question_set)
        summaries = []
        for module in sorted(by_module, key=lambda m: (m is None, m.year_name.casefold() if m else "", m.module_name.casefold() if m else "", m.year_name if m else "", m.module_name if m else "")):
            breakdown = []
            items = []
            needs_setup = 0
            for question_set in sorted(by_module[module], key=lambda s: (
                s.kind is not QuestionSetKind.PROBLEM_SHEET, s.display_order is None,
                s.display_order if s.display_order is not None else 0,
                s.display_name.casefold(), s.id,
            )):
                if question_set.setup_state is not SetupState.READY:
                    needs_setup += 1
                    continue
                set_questions = tuple(by_set[question_set.id])
                leaves = leaf_questions_in_display_order(set_questions, question_set.id)
                set_items = tuple(ReviewItem(
                    module, question_set, leaf,
                    visible_question_label(leaf.id, set_questions), tuple(histories[leaf.id]),
                    frozenset(bookmark_ids[leaf.id]),
                ) for leaf in leaves)
                progress = calculate_progress(question_set, set_questions, tuple(
                    item.latest for item in set_items if item.latest is not None
                ))
                breakdown.append(QuestionSetProgressSummary(question_set, _counts(set_items), progress))
                items.extend(set_items)
            summaries.append(ModuleProgressSummary(module, _counts(tuple(items)), tuple(breakdown), needs_setup, tuple(items)))
        return tuple(summaries)
