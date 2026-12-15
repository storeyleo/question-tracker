"""Tracker-only appearance values and local QSettings persistence."""

from __future__ import annotations

from dataclasses import dataclass, fields
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PySide6.QtCore import QSettings


@dataclass(frozen=True, slots=True)
class TrackerAppearance:
    question_box_size: int = 50
    horizontal_question_spacing: int = 2
    attempt_stack_offset: int = 4
    hierarchy_heading_text_size: int = 10
    hierarchy_line_thickness: int = 1
    label_text_size: int = 10
    label_text_colour: str = "#202124"
    letter_text_size: int = 10
    question_box_height: int = 0  # Follow the width for existing square preferences.
    wrapped_row_spacing: int = 0
    sheet_spacing: int = 4
    tab_padding: int = 18
    history_spacing: int = 2
    sheet_title_size: int = 14
    sheet_note_size: int = 12
    label_height: int = 20
    bookmark_size: int = 12


DEFAULT_APPEARANCE = TrackerAppearance()

# Safety bounds for persisted input, not additional appearance settings.
_BOUNDS = {
    "question_box_size": (1, 256),
    "horizontal_question_spacing": (0, 128),
    "attempt_stack_offset": (0, 64),
    "hierarchy_heading_text_size": (1, 96),
    "letter_text_size": (1, 96),
    "hierarchy_line_thickness": (1, 16),
    "label_text_size": (6, 32),
    "question_box_height": (0, 256),
    "wrapped_row_spacing": (0, 96),
    "sheet_spacing": (0, 128),
    "tab_padding": (0, 64),
    "history_spacing": (0, 24),
    "sheet_title_size": (8, 36),
    "sheet_note_size": (6, 32),
    "label_height": (1, 96),
    "bookmark_size": (4, 48),
}
_PREFIX = "trackerAppearance/"


def tracker_appearance_bounds(name: str) -> tuple[int, int]:
    """Numeric control limits shared with persisted-value validation."""
    return _BOUNDS[name]


def _validated(name: str, value: object) -> int | str:
    default = getattr(DEFAULT_APPEARANCE, name)
    if name == "label_text_colour":
        if isinstance(value, str):
            from PySide6.QtGui import QColor
            colour = QColor(value)
            if colour.isValid():
                return colour.name()
        return default
    # QSettings may return either integer values or strings from an INI file.
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        return default
    try:
        number = int(value)
    except (ValueError, OverflowError):
        return default
    minimum, maximum = _BOUNDS[name]
    return max(minimum, min(maximum, number))


def _settings(settings: QSettings | None) -> QSettings:
    if settings is not None:
        return settings
    from PySide6.QtCore import QSettings

    return QSettings("Question Tracker", "Question Tracker")


def load_tracker_appearance(settings: QSettings | None = None) -> TrackerAppearance:
    settings = _settings(settings)
    return TrackerAppearance(**{
        field.name: _validated(
            field.name,
            settings.value(_PREFIX + field.name, getattr(DEFAULT_APPEARANCE, field.name)),
        )
        for field in fields(TrackerAppearance)
    })


def save_tracker_appearance(
    appearance: TrackerAppearance, settings: QSettings | None = None
) -> None:
    settings = _settings(settings)
    for field in fields(TrackerAppearance):
        settings.setValue(
            _PREFIX + field.name, _validated(field.name, getattr(appearance, field.name))
        )
    settings.sync()


def reset_tracker_appearance(settings: QSettings | None = None) -> TrackerAppearance:
    save_tracker_appearance(DEFAULT_APPEARANCE, settings)
    return DEFAULT_APPEARANCE
