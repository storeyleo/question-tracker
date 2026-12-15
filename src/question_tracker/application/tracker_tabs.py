"""Per-module Tracker organisation, independent of file roles and sheet order."""
from dataclasses import dataclass, replace
from uuid import uuid4

from question_tracker.domain.library import LibraryModule
from question_tracker.domain.tracking import QuestionSet, QuestionSetKind
from question_tracker.persistence.database import Database


@dataclass(frozen=True)
class TrackerTab:
    id: str
    name: str
    boxes: int = 15
    sheets: bool = False
    papers: bool = False


DEFAULT_TABS = (
    TrackerTab("examples", "Example sheets", sheets=True),
    TrackerTab("assessed", "Assessed sheets"),
    TrackerTab("papers", "Past papers", papers=True),
)


class TrackerTabs:
    def __init__(self, database: Database, module: LibraryModule):
        self.database = database
        self.key = (module.year_name.casefold(), module.module_name.casefold())
        with database.read() as db:
            db.execute("BEGIN")
            self.tabs = tuple(TrackerTab(*row) for row in db.execute(
                "SELECT tab_id, name, boxes, accepts_sheets, accepts_papers FROM tracker_tabs "
                "WHERE year_key=? AND module_key=? ORDER BY position", self.key
            )) or DEFAULT_TABS
            self.assignments = dict(db.execute(
                "SELECT question_set_id, tab_id FROM tracker_tab_sheets WHERE year_key=? AND module_key=?",
                self.key,
            ))

    def target(self, sheet: QuestionSet) -> str:
        if sheet.id in self.assignments:
            return self.assignments[sheet.id]
        paper = sheet.kind == QuestionSetKind.PAST_PAPER
        return next(tab.id for tab in self.tabs if (tab.papers if paper else tab.sheets))

    def _save(self, tabs, assignments=None):
        assignments = self.assignments if assignments is None else assignments
        with self.database.transaction() as db:
            # Replace only this module's layout. Cascades remove membership rows,
            # never the question sets they point to.
            db.execute("DELETE FROM tracker_tabs WHERE year_key=? AND module_key=?", self.key)
            db.executemany("INSERT INTO tracker_tabs VALUES (?, ?, ?, ?, ?, ?, ?, ?)", [
                (*self.key, t.id, t.name, i, t.boxes, t.sheets, t.papers) for i, t in enumerate(tabs)
            ])
            db.executemany("INSERT INTO tracker_tab_sheets VALUES (?, ?, ?, ?)", [
                (*self.key, sheet_id, tab_id) for sheet_id, tab_id in assignments.items()
            ])
        self.tabs = tuple(tabs)
        self.assignments = assignments

    def _tab(self, key):
        for tab in self.tabs:
            if tab.id == key:
                return tab
        raise ValueError("Unknown tab.")

    def name_tab(self, name, key=None):
        name = name.strip()
        if not name:
            raise ValueError("Enter a tab name.")
        if any(t.id != key and t.name.casefold() == name.casefold() for t in self.tabs):
            raise ValueError("A tab with that name already exists.")
        if key is None:
            key = uuid4().hex
            self._save((*self.tabs, TrackerTab(key, name)))
        else:
            self._tab(key)
            self._save([replace(t, name=name) if t.id == key else t for t in self.tabs])
        return key

    def save_widths(self, widths):
        self._save([replace(tab, boxes=widths[tab.id]) for tab in self.tabs])

    def resize(self, key, boxes):
        if boxes < 1:
            raise ValueError("Choose a positive number of boxes.")
        if self._tab(key).boxes != boxes:
            self._save([replace(t, boxes=boxes) if t.id == key else t for t in self.tabs])

    def move(self, key, index):
        tab = self._tab(key)
        tabs = list(self.tabs)
        tabs.remove(tab)
        tabs.insert(index, tab)
        self._save(tabs)

    def assign(self, sheet_id, key):
        self._tab(key)
        self._save(self.tabs, {**self.assignments, sheet_id: key})

    def remove(self, key, destination):
        if key == destination or len(self.tabs) == 1:
            raise ValueError("Keep at least one tab.")
        removed = self._tab(key)
        target = self._tab(destination)
        # Transfer implicit assignments too, including sheets currently filtered out.
        merged = replace(target, sheets=target.sheets or removed.sheets, papers=target.papers or removed.papers)
        self._save([merged if t.id == destination else t for t in self.tabs if t.id != key],
                   {s: destination if t == key else t for s, t in self.assignments.items()})
