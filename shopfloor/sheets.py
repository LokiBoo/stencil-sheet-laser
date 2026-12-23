"""Sheets at the laser.

Stencils of one foil thickness are nested onto one steel sheet and cut in one
go. At the laser the operator starts the sheet, which picks its type and takes
it from stores, scans the travellers of the stencils on it, and completes it.

Every function here takes the whole event log and looks only at live events.
"""

from __future__ import annotations

from collections.abc import Iterable

from .events import Event, in_order, live

START = "laser.start"
SCAN = "laser.scan"
COMPLETE = "laser.complete"
SCRAP_SHEET = "laser.scrap-sheet"


def sheet_events(events: Iterable[Event], sheet_id: str) -> list[Event]:
    """Everything recorded against a sheet, in the order it happened."""
    return [e for e in in_order(live(events)) if e.sheet_id == sheet_id]


def sheet_type(events: Iterable[Event], sheet_id: str) -> str | None:
    """The sheet type picked at the sheet's latest start."""
    starts = [e for e in sheet_events(events, sheet_id) if e.event_status == START]
    return starts[-1].payload.get("item") if starts else None


def sheets_of(events: Iterable[Event], traveller_id: str) -> list[str]:
    """The sheets a traveller was scanned onto, oldest first."""
    found: list[str] = []
    for e in in_order(live(events)):
        if e.event_status == SCAN and e.traveller_id == traveller_id and e.sheet_id not in found:
            found.append(e.sheet_id)
    return found


def is_complete(events: Iterable[Event], sheet_id: str) -> bool:
    """Whether the sheet's latest start, completion or scrap is a completion."""
    marks = [e for e in sheet_events(events, sheet_id) if e.event_status in (START, COMPLETE, SCRAP_SHEET)]
    return bool(marks) and marks[-1].event_status == COMPLETE
