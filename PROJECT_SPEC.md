# Question Tracker

## Purpose

Question Tracker is a local desktop application for organising university
problem sheets, solutions and past papers and tracking performance on
individual questions.

The initial target platform is Windows, but the architecture should avoid
unnecessary Windows-specific dependencies so that macOS and Linux versions
remain practical in the future.

---

## Technology

- Language: Python
- Desktop framework: PySide6 / Qt 6
- Database: SQLite
- Initial platform: Windows
- Future platforms: macOS and Linux
- Application is local-only with no accounts or authentication.

Platform-independent APIs and pathlib should be preferred over
Windows-specific implementations where practical.

---

## Managed File Library

Question Tracker maintains its own file library.

Example:

Question Tracker/
└── files/
    └── Year 2/
        └── Linear Algebra/
            ├── Problem Sheets/
            ├── Problem Sheet Solutions/
            └── Past Papers/

Year and module names are user-created folder names rather than separate
metadata-heavy entities.

Users may create folders and copy PDFs into the library manually.

The application should detect newly created folders and PDFs.

Newly detected PDFs may remain in a "Needs setup" state until configured.

### File types

The three primary imported document types are:

- Problem Sheet
- Solution
- Past Paper

A problem sheet or past paper normally has one main PDF.

A question set may have zero, one or multiple associated solution/reference
PDFs.

Use Tools → Link PDFs for one confirmation table. Suggest unambiguous
filename matches within a module, ignoring common question and solution
terms, separators and numeric padding. Preserve existing links and require
confirmation before adding any. Present suggestions together on explicit
library refresh or after importing one or more PDFs of a single type.
Skip conflicting filenames in a batch and report them without replacing files.

Default to one solution per sheet and one sheet per solution. Allow explicit
additional or shared links. Drag a solution onto a question PDF in the
managed library to confirm a link. The chain icon beside a linked Tracker
title opens the ordered solutions editor. Unlinking preserves the PDFs.

If a managed PDF is deleted outside the application, its tracking data should
remain and the document should be displayed as missing so that the PDF can be
replaced.

Replacing a PDF must preserve questions, attempts, notes, bookmarks and other
tracking data.

Paths stored in the database should be relative to the managed library root
where practical.

---

## Question Sets

Problem sheets and past papers use the same underlying question-set model.

Each question set may contain:

- Main PDF
- Associated solution/reference PDFs
- Display name independent of filename
- Questions
- Topic headings
- General notes
- Completion/mastery information

---

## Question Structure

Questions support up to three levels.

Examples:

1
1.a
1.a)i

Only leaf questions are markable.

A question that has children acts only as a parent/container.

Question identity must be independent of its visible number/label so that
reordering does not lose tracking history.

Question navigation follows visible left-to-right order.

Example:

1.a → 1.b → 1.c → 2.a → 2.b → 3 → 4.a)i

### Creating question structures

A PDF may be imported without immediately creating its question structure.

The initial implementation may use a simple manual question editor.

The intended future interface is similar to Microsoft Word's table-size
picker:

- Drag horizontally to create main questions.
- Drag downward from a question to create subquestions.
- Drag downward again to create third-level subquestions.

Question structures can be edited later from the Question Tracker screen.

Questions should support drag-and-drop reordering.

If a marked parent question is later split into children, its existing history
moves to the new leftmost leaf by default.

Deleting a question containing tracking data must warn the user and provide
options to:

- Cancel
- Permanently delete the data
- Move the history to another question

---

## Question Labels (stored as topics)

Each leaf question can have multiple reusable labels from its own sheet.
Migration 009 removes the single-label index and preserves existing assignments.
Each question and label pair is unique. Selecting a parent in Question Setup
applies edits to its descendant leaves. Transferring history combines the source
and destination labels. Splitting a question moves all labels to its first child.

Labels have a title, display order, colour, font size and band height. Auto uses
Tracker appearance settings. Explicit font sizes range from 6 to 32 pixels,
and heights range from 1 to 96 pixels. Store overrides with the label.

Tracker and compact Marking show one band per row. A label starts with its
title at the left edge of each run and restarts on a wrapped row. Only shared
columns split vertically, in display order. Divide the tallest requested band
height equally between overlapping labels. Fit text to each slice and show
all names on hover. Toolbar actions toggle individual labels or clear all.
Undo restores the precise assignments of every selected question.

---

## Attempts

Every time a leaf question is assigned a colour/status, a new attempt is
created automatically.

There is no separate "new attempt" action.

Each attempt stores:

- Status
- Timestamp
- Optional note

Existing attempts can be selected and edited if the user marked one
incorrectly.

Attempt history must not be overwritten.

### Statuses

Initial default statuses/keybinds:

1 = Green
    Correct

2 = Orange
    Partial / needs reattempt

3 = Red
    Incorrect

4 = Dark red
    Did not know how to start

An empty square indicates that no attempt exists.

Colours and keybinds may become user-configurable later.

### Attempt display

Both the main tracker and the compact tracker in Marking show the latest
attempt as a solid square. Up to three
earlier attempts appear as thin strips underneath, most recent first. An
unattempted question has a transparent square with a thin grey outline.

Click a square to select it. Double-click a filled square to edit the latest
attempt, or click a strip to edit that attempt. History in the floating
toolbar and the question context menu open the full attempt history.
Double-clicking an empty square also opens history. Keep every attempt in
storage unless the user explicitly deletes it.

---

## Keyboard Navigation

The marking workflow should be extremely fast.

Default controls:

Left / Right Arrow
    Move between leaf questions.

1 / 2 / 3 / 4
    Add an attempt with the corresponding status.

Keyboard shortcuts should be implemented so that an entire problem sheet can
be marked with minimal mouse interaction.

Custom keybinds may be implemented later.

---

## Notes and Bookmarks

Three levels of notes are supported:

- Question-set note
- Question note
- Attempt note

Tracker and compact Marking show a folded corner on questions with notes.
Selection shows the existing note below the box, or above when space is tight.
Click the note or Note button to edit. Typing starts or appends to a note.
Keys 1-4 retain marking shortcuts until editing starts. Multiline edits save
on pause and focus loss, with one undo step per editing session.

Tracker displays the setup General note beside each sheet title. Click to
edit, Enter or leave to save, Escape to cancel. Empty sheets show an Add note
hint on hover. Keep the full text accessible when the header is clipped.

Store plain text. Render $inline$ and $$display$$ expressions offline using
Matplotlib Mathtext in previews, attempt history and Review. Unsupported
expressions remain visible as source. Keep sheet headers on one line.

In Tracker and compact Marking, Shift-click selects a range in visible
question order, including wrapped rows of the same sheet. Ctrl-click toggles
individual boxes. A normal click selects one question. Switching sheets starts
a new selection. Preserve highlights through tab resizing and bulk actions.

Apply a result, a sheet label, a bookmark type or a note to all selected
questions in one undo step. Only single marks auto-advance. A partially
assigned bookmark is added to the remaining questions. When notes differ,
append shared text on a new line and retain each original. Matching notes
can be edited together. History applies to one question at a time.

Questions (including parents) may carry multiple independent bookmark types.
Migration 006 creates UUID-backed Bookmark, Revisit and Important type records
and a question_bookmarks join table. Every old true bookmark becomes a Bookmark
assignment; old false values remain unbookmarked. The old boolean column and
Question.bookmarked are compatibility summaries maintained by assignment
triggers, not independent writable bookmark state. Deleting questions or types
cascades only the corresponding assignments.

The existing Tracker/Marking bookmark button quickly toggles the first type in
stored order. The visible dropdown arrow opens checkable type actions and a small management
dialog. Names are trimmed, non-empty and case-insensitively unique. Renames
preserve identity. Deletion is confirmed and removes only that type's markers;
the dialog clears Undo/Redo history so commands cannot reference a deleted type.
If the first type is deleted, the next becomes the quick-toggle type; if all are
deleted, clicking opens management to create a type. The editor's checkbox also
toggles this first type, without affecting other types.

Bookmark toggles use the existing shared undo stack and restore only the chosen
type. History transfers union all types. Review's Bookmarked filter includes
any marker, and individual type filters use stored type names. Service APIs
also query all bookmarked questions or one type independently.

Bookmarks are independent of attempt colour/status. Migration 008 gives
each bookmark type a persistent RGB colour. Bookmark, Revisit and Important
start blue, amber and red. Users can change a type's colour in Manage bookmark
types and undo the change. Renaming preserves colour and assignments.

Tracker and compact Marking display up to three overlapping ribbons at the
top right, in type order, with the first in front. Hovering the square lists
every assigned type. Keep the square clickable and preserve the note fold.
Use matching icons in type menus, filters and Review.

---

## Completion and Mastery

A question set is considered Attempted/Complete when every leaf question has
at least one attempt.

A question set is Mastered when every leaf question's latest attempt is green.

Orange, red or dark-red questions therefore do not make a question set
unattempted, but they prevent it from being mastered.

Unconfigured PDFs are shown separately as "Needs setup" rather than incomplete.

Colour filtering should use each question's latest attempt.

Review groups questions by their latest result and supports filtering by
each colour, including a separate option for unattempted questions.

---

## Main UI

### Phase 1 — Shared navigation and appearance

Use a compact productivity interface with a neutral light theme and a dark
charcoal theme. View → Dark mode toggles the theme manually. Use monochrome
line icons, slightly rounded controls, subtle separators, clear keyboard
focus, and no animations. Preserve the meaning of attempt and label colours.
Use the shared styles in ui/shell.py throughout the redesign.

Place File, Edit, View and Tools at the left, followed by Back and Forward.
Centre the four icon-only workspace buttons when space permits, with hover
tooltips, accessible names and an active-page indicator. Keep Undo and Redo
at the right, disabled when unavailable. Preserve all keyboard
shortcuts. File contains creation, PDF imports, managed library, exports,
portable import and library location. Edit contains undo and redo. View
contains the library toggle, tracker zoom, tracker appearance and theme.
Tools includes setup, question sets, a fresh marking workspace, group
creation and library refresh. Everyday PDF controls stay in the viewer.

Start at Home with the managed library open. Remember its width under
ui/v1/libraryWidth. Keep the current open or closed state, tab, expanded
folders and scroll position when switching workspaces during the session.
Tracker and Marking independently resume their last workspace,
including after restart. If a saved choice is unavailable, allow selection
from Home or the Marking file browsers. A new marking workspace remains
available independently of the saved selection.

### Phase 1 — Home

Use a centred, vertically scrolling list organised by academic year, then
group where applicable. Show Other for an unnamed year. Year and group
headings collapse independently. Each module row shows just its name, with
progress counts in a tooltip. Open a ready module in Tracker. For modules
awaiting setup, select the corresponding setup entry. For empty modules,
show the library folder.

Each year can have optional organisational groups (for example Physics or
Maths). New Group, Rename and Delete actions manage them. Group names are
trimmed, non-empty and unique within a year ignoring case. Groups and modules
start in alphabetical order. Drag rows to reorder modules within a year
or to move them between groups. Save manual order locally.

Drop a module onto another year to move its directory and all contents
after confirmation. Offer to rename the incoming module on a conflict.
Match its group by name if possible, otherwise use Ungrouped. Dropping
directly onto a group overrides automatic matching. Preserve file identities,
tracking data and tracker tab assignments. Keep dragging separate from
clicking, including for
modules awaiting setup. Right-click a module to browse it or change its
group. Right-click a year or group to create a group. Existing groups also
offer rename and confirmed deletion.

These groups are persistent organisation metadata, not physical library
folders. Migration 005 adds UUID-backed module_groups and a separate assignment
table keyed by the existing case-folded year/module identity. Renaming keeps
the group UUID; deleting a group removes only its assignments, returning modules
to Ungrouped. No PDFs, module folders, question sets or tracking records move or
change. Scanning/importing files leaves assignments intact. The Managed Library
tree continues to represent the physical hierarchy and keeps its existing
session expansion behaviour. An external module/year folder rename changes
the existing identity; group assignments are not automatically inferred for it.

The optional managed library sidebar is available from every page and
remains in its chosen state on navigation. Its tabs contain the physical file browser, Needs
setup and All sets. Retain folder expansion, file replacement, setup,
editing, references, Tracker and Marking routes. Direct filesystem changes
and PDF imports remain supported.

---

## Question Tracker Screen — Phase 2

Each module has side-by-side tracker tabs. Start with Example sheets for
problem sheets, Assessed sheets, and Past papers for exams. Use Tabs to add
or jump to a column and toggle proportional vertical scroll synchronisation.
By default each column scrolls independently under a pinned heading. Scroll
horizontally to reach columns outside the viewport. Drag headings to reorder.
The heading menu offers rename, move, reset width and remove. Removing a tab
requires a destination for its contents and future imports. Keep at least one tab.

Right-click a sheet title to move it between tabs. Store layout and assignments
per module in SQLite without moving PDFs or changing question set types.
Click a sheet title to open its PDF in Marking. Hover over progress counts for
completion and mastery details. Tools → Browse and reorder sheets retains the
library order within categories.

Use compact sheet spacing and a default horizontal gap setting of 2 px.
Show question identifiers and any part identifiers that head further subparts. Omit
the final subpart labels and remove unused heading rows. Put a standalone
identifier directly above its square. For groups, place the identifier over
the first square and extend a grey rule to the right across the group.
Show full identifiers on hover, including on history strips. View → Tracker
appearance controls number and letter sizes independently. The existing
hierarchy heading size preference controls numbers.

View → Tracker appearance offers Compact, Default and Comfortable presets
and custom sliders with numeric inputs. Preview without saving. Apply or OK
saves globally and Cancel restores the last applied values. Box height can
follow width or be set independently. Configure gaps between boxes, rows,
sheets and history strips, tab padding, strip height, label height, heading
and note sizes and bookmark size. Share applicable settings with the Marking
strip. Show general notes beside titles and coloured ribbons on bookmarked
questions.

Autofit beside Tabs is a persistent toggle, initially off. Allocate spare
width by total questions and longest sheet per tab, reserving space for
the widest indivisible group and a 160 px minimum per column. Refit when
the viewport, zoom, layout or content changes. Allow horizontal scrolling
if the minimum widths cannot fit. Turning Autofit off restores manual widths.
Dragging a divider starts from the fitted widths and disables Autofit.

Each tab starts at 15 boxes per row. Drag its right divider to rewrap the
column in whole-box increments. Save the width in boxes across zoom changes.
Keep each top-level family together if it fits on a row. For larger families,
keep all children of each first-level part together, widening the tab when
necessary. Repeat headings and label
bands when they cross a row break. Wrapping changes only the display.

A floating toolbar stays at the bottom centre and shows the selected
question, four marking colours, bookmarks, notes and History. Hide the
toolbar when there is no visible selection. Keep the selected question above
it during keyboard navigation. Tracker zoom leaves toolbar controls unchanged.

Render a thin rectangular band for each contiguous run of a label, with
left-aligned text. Label text size and colour preview live and persist on Apply in
the existing QSettings preferences. Text sizes are specified at the default
60% zoom. History strip thickness reuses the saved attempt_stack_offset
preference and is bounded to keep the strips thinner than the square.

The compact tracker header contains Edit Questions and Open Marking. Its bookmark
filter offers All Questions, All Bookmarked (any type), and each stored bookmark
type. Filtering never changes tracking data, preserves a still-visible
selection, and otherwise chooses a sensible visible leaf.

When the tracker opens, its existing selected leaf (or the first available
leaf) is immediately keyboard-navigable. Left and Right move through visible
leaves in display order, while Up and Down retain cross-sheet navigation.
Navigation keeps the selected cell visible and is suppressed while a text
editing control has focus.

---

## Marking Workspace — Phase 3

Start with a single PDF pane. Open a selected file, including a standalone
solution, in that pane. For a sheet with one main PDF, open it directly.
Otherwise show the file browser. Each pane has a back button to return to
its own browser without changing the question being marked.

Side by side opens a second pane with a draggable divider. If the main PDF
belongs to one sheet with one linked solution, open that solution. Highlight
multiple candidates in the file browser on initial entry. If no solution
is linked, offer Link solution and Browse files in the empty pane.
Changing the sheet in the bottom tracker opens its main PDF at the start
and, in comparison view, its first ordered solution at the start.
Manual document choices override these until the next sheet change. Keep the current comparison and divider position when
toggling the second pane off and on. Choosing a different primary document
in single view clears the old comparison. After restarting, resume in
single view and load the saved second file when Side by side is turned on.

Each pane has its own page controls, page number, zoom, fit to width,
fit to page and Find. Fit paired documents to the pane width by default
and respect manual zoom choices. Move fit controls into the overflow menu
when space is limited. Rotate clockwise turns the document in that pane
by 90 degrees in memory and leaves the stored PDF unchanged.

Ctrl+F searches the active pane. Up and Down navigate its pages. With two
PDFs open, optional Sync scrolling links the relative vertical positions
of the documents so they can have different lengths and zoom levels.

The collapsible bottom tracker is shared by both panes. Keep the selected
question visible during keyboard navigation. Use the same attempt squares,
history strips and topic bands as Tracker. Keep marking, notes, bookmarks
and attempt history accessible from the compact controls.

## Review — Phase 4

Choose Module, Subject or Year. A subject is a Home module group within one
year. Include ungrouped modules in that year's totals. Keep unassigned sets
separate. Show only scopes with question sets. For a year or subject, use
By module to compare module totals and expand each module to see its sets.
Prefix sheet names in the filter and question list with the module name.
Preserve the selected scope on refresh and return from Tracker or Marking.

Show the selected scope's attempted and mastered counts, distribution of
latest results, and number of bookmarked questions. Count only leaf questions
in ready sheets and papers. Report sets needing setup separately. Keep the
scope totals stable as the list is filtered. Click a result or bookmark count
to apply that filter and click again to show all questions.

By question set expands a breakdown of attempted and mastered counts and
completion for each sheet or paper. Select a row or use the question set menu
to limit the results to one set. Keep the breakdown collapsed on first entry.

Default to Needs reattempt, covering partial, incorrect and no-start results.
Also offer all questions, individual results, unattempted questions, all
bookmarks and each named bookmark type. Show the stored bookmark names.
Use sheet order by default. Sorting by status puts no-start questions first,
then incorrect, partial, correct and unattempted. Most recent uses the latest
attempt time and puts unattempted questions last. Break ties in sheet order.

The Results column shows the latest attempt as a solid status-coloured square.
Earlier attempts appear to its right as thinner vertical strokes, newest first
and oldest on the right. Preserve Tracker's tie-breaking order. Hovering a
mark shows its result, time and attempt note. Show a count of older attempts
when space runs out and reveal more as the column widens. Unattempted questions
remain identifiable. Counts, filtering and sorting use only the latest result.

Show the question note in a single-line Notes column with inline maths. Keep the
full question note and latest attempt note below the table. In narrow windows
move the latest attempt date to the selected question detail above the list.

Allow dragging headers to reorder and dragging dividers to resize all columns
in both Review tables. Save widths and order independently in local preferences.
Fit untouched columns to available space. Right-click a header to reset that
table. Changing Review scope, filters or sorting preserves these preferences.

Enter or double-click
opens Tracker. Both Tracker and Marking open on the selected question. Refresh
results on return, preserving the module, sheet, filter, sort order, breakdown
visibility and selected question where available. Filtering is read-only.

## Tools and dialogs — Phase 5

Use the shared light and charcoal dialog styles, section headings, neutral
dividers and clearly distinguished primary actions. Keep native file and
colour pickers. Destructive confirmations default to Cancel. Keep the
option to move history when deleting questions that contain tracking data.

Question setup shows the hierarchy and selected question details side by
side with a draggable divider. For a linked main PDF, show a read-only
preview on the right, initially fitted to width. Allow resizing and hiding
the preview without losing the current page. Include page navigation, zoom,
fit, rotation and find (Ctrl+F). Missing or unreadable files must not block
editing. Unlinked sets retain the full editor width. The preview has its
own page and zoom state, independent of Marking.

Question Setup has a Counters dialog beside Quick builder. Migration 010
stores the three choices per sheet. Existing sheets default to numbers,
lowercase letters and lowercase Roman numerals. Each level supports numbers,
letters and Roman numerals in either case, or a custom ordered list of
unique, non-empty comma-separated entries. Letters continue from z to aa.
Show live previews and refuse to repeat an exhausted custom sequence.

Use the same counters in the grid, Quick builder and editable manual suggestions.
Skip used root identifiers and restart each child sequence under its parent.
Changing counters alone preserves existing identifiers. Users can explicitly
renumber individual levels in display order after confirmation. Save settings
and renaming together, retaining question IDs and all linked tracking data.

The Add questions grid is open by default. Hover or drag down the Question
column to preview roots. Move right to add a part and right again to add
a subpart. Moving down continues at that
level. Move left before continuing at a higher level. Each row represents
one markable question. Support the wheel, arrow keys and dragging at the
edge for long structures. Click, release a drag inside the grid or press
Enter to append the preview in one transaction. Escape or leaving the grid
cancels the preview. Use the next unused identifiers and preserve existing data.
Keep individual root, sibling and child commands under Manual. Allow the
grid to be collapsed for editing the saved hierarchy.

Edits save automatically. The Quick builder
shows how many markable questions the proposed structure adds before saving.
Selecting a label row allows renaming, reordering, recolouring or deleting it.
Ticking or clearing a checkbox changes only that label for the selected
leaves. A partial check indicates a mixed selection. Keep the label
controls usable before the first question is created.

PDF imports preview the year, module, category and destination name. Keep
inline year and module creation and the confirmation for replacing an
existing file. Manage linked solutions independently of their PDF files.

Tracker appearance groups question settings separately from headings and
labels. Apply saves without closing, OK saves and closes, and Cancel discards
unapplied changes including a pending reset. Bookmark management identifies
the default type and retains selection after creation and renaming. Attempt
history and editing use the tracker colours alongside text labels.

File → Backups and transfer opens the database export, portable export and
portable import options together with a copyable backup folder path.
Validate a portable bundle before asking to replace the current library.
Make clear that the safety copy covers only the database.

## Responsive layouts and consistency — Phase 6

Keep File, Edit, View and Tools visible as the window narrows. Elide long
module and sheet names, keeping the full names in tooltips. The library dock
shares the current theme and provides a read-only, copyable folder path.

Reflow Tracker actions below the title when necessary. Compact bookmark
buttons retain their menu, full accessible name and tooltip. In Marking,
keep page and zoom controls together on a second row in narrow panes. Allow
horizontal scrolling for very small panes. Keep the reading position when
resizing fitted documents and preserve the active question and search.

In Review, wrap the status counts and filters to suit the available space.
In narrow layouts show the selected question's latest attempt time beside
the sort control. Restore the timestamp column as the list widens. Resizing
does not change the module, selection, filter, sort order or tracking data.

## Future UI Features

Not required for the first build but the architecture should not prevent:

- Configurable colours
- Configurable keybinds

---

## Persistence

All changes should be saved automatically to SQLite as they occur.

The application should support Undo and Redo.

Default shortcuts:

Ctrl+Z = Undo
Ctrl+Y = Redo

Undo and Redo must remain available from the Edit menu.

The implementation should distinguish between correcting/editing an existing
attempt and undoing the creation of an attempt.

---

## Backups

On startup, save at most one automatic database backup per local calendar
day and retain the latest 14. Keep pre-import safety copies separate from
automatic backup rotation. PDFs are included in portable exports.

---

## Export and Import

Two export types are desirable:

### Database-only export

Exports tracking data without PDFs.

### Portable export

Creates a portable archive approximately:

QuestionTrackerExport.zip
├── question-tracker.db
└── files/
    ├── Year 1/
    ├── Year 2/
    └── ...

The portable bundle should be usable when moving between computers and,
eventually, operating systems.

Initial portable import behaviour may replace the current library.

Merging two libraries can be implemented later.

Application preferences such as custom colours, keybinds and window layout do
not need to be included initially.

---

## Development Principles

The first build should prioritise:

- Correct data modelling
- Reliable persistence
- Basic file management
- Basic question tracking
- Fast keyboard marking
- Maintainable architecture

Advanced visual polish and optional features should be added after the core
workflow is reliable.

# Persistent UI state and mouse navigation

Machine-local UI preferences use QSettings under versioned `ui/v1/` keys,
separately from the database and tracker appearance values. Tracker zoom is
global, defaults to 60%, and restores within the supported 50–160% range.
Zoom is saved when the user changes it.

Under ui/v1, dark saves the manual theme, home stores expanded states by
year and group, and resume stores the last Tracker and Marking IDs. Save
resume state on navigation and normal close. Clear the saved destinations
when replacing the library. Leave legacy Home splitter settings unused.

Home's per-folder Expand all action remains active for that branch during the
current run, including newly discovered descendants and returns to Home. This
intent is not saved across launches.

The main window maintains back/forward screen history through its existing
screen-opening methods. Unconsumed Back/Forward mouse-button releases navigate
that history; embedded widgets accepting these events keep control. Ordinary
mouse buttons are unchanged. New destinations discard forward history; bundle
replacement resets history. History records tracker question selection and
Review selection and filters when leaving a screen. It keeps no old widgets.
It does not record every internal pane, scroll, or tree interaction.

The bookmark control distinguishes default-on from other-types-only and lists active types in its tooltip. Dropdown checkmarks reload for the selected question on opening, including after Undo/Redo.

Used labels share one horizontal grid band in Tracker and compact Marking. Each contiguous run keeps its column span; non-contiguous assignments never span intervening questions with another label. Unused labels add no widget.
