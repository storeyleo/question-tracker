from dataclasses import dataclass


BOOKMARK_COLOURS = ('#3478D4', '#E39A24', '#D94658', '#9062D4', '#159982', '#D1589A')


@dataclass(frozen=True, slots=True)
class BookmarkType:
    id: str
    name: str
    sort_order: int
    colour: str = BOOKMARK_COLOURS[0]
