"""The event log: one row for each thing that happened at a station.

Events are append-only. A mistake is corrected with a new ``event.void`` row
that names the event it cancels (``voids_id``) and gives a reason. Nothing is
edited or deleted, so the log is the history.

The log is a JSON Lines file, in the order the rows were written. Several
programs write to it, so a row is appended, and gets its id, under a file lock.
"""

from __future__ import annotations

import json
import os
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

# The event_status of a row that cancels another.
VOID = "event.void"


@dataclass(frozen=True)
class Event:
    """One thing that happened at a station."""

    id: int
    created_at: datetime
    station_id: str
    event_status: str
    traveller_id: str | None = None
    sheet_id: str | None = None
    operator_id: str | None = None
    payload: dict = field(default_factory=dict)
    voids_id: int | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "created_at": self.created_at.isoformat(),
            "station_id": self.station_id,
            "event_status": self.event_status,
            "traveller_id": self.traveller_id,
            "sheet_id": self.sheet_id,
            "operator_id": self.operator_id,
            "payload": self.payload,
            "voids_id": self.voids_id,
        }

    @classmethod
    def from_dict(cls, row: dict) -> Event:
        return cls(
            id=row["id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            station_id=row["station_id"],
            event_status=row["event_status"],
            traveller_id=row.get("traveller_id"),
            sheet_id=row.get("sheet_id"),
            operator_id=row.get("operator_id"),
            payload=row.get("payload") or {},
            voids_id=row.get("voids_id"),
        )


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Hold a lock file that other programs also wait for."""
    with path.open("a+b") as fh:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh, fcntl.LOCK_EX)
            yield  # Closing the file releases the lock.


class EventLog:
    """Events kept in a JSON Lines file. Rows are only ever appended."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._events: list[Event] = []
        self._read_to = 0
        self._locked = False
        self._refresh()

    def _refresh(self) -> None:
        """Read the rows added to the file since we last looked."""
        if self.path.exists():
            with self.path.open("rb") as fh:
                fh.seek(self._read_to)
                self._events += [Event.from_dict(json.loads(line)) for line in fh if line.strip()]
                self._read_to = fh.tell()

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Keep other writers out, starting from the rows they have already written."""
        if self._locked:
            yield
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with _file_lock(self.path.with_name(self.path.name + ".lock")):
            self._locked = True
            try:
                self._refresh()
                yield
            finally:
                self._locked = False

    def __iter__(self) -> Iterator[Event]:
        return iter(list(self._events))

    def __len__(self) -> int:
        return len(self._events)

    def get(self, event_id: int) -> Event | None:
        return next((e for e in self._events if e.id == event_id), None)

    def append(
        self,
        *,
        created_at: datetime,
        station_id: str,
        event_status: str,
        traveller_id: str | None = None,
        sheet_id: str | None = None,
        operator_id: str | None = None,
        payload: dict | None = None,
        voids_id: int | None = None,
    ) -> Event:
        """Write one event to the end of the log and return it with its id."""
        with self.locked():
            event = Event(
                id=max((e.id for e in self._events), default=0) + 1,
                created_at=created_at,
                station_id=station_id,
                event_status=event_status,
                traveller_id=traveller_id,
                sheet_id=sheet_id,
                operator_id=operator_id,
                payload=dict(payload or {}),
                voids_id=voids_id,
            )
            with self.path.open("ab") as fh:
                fh.write((json.dumps(event.to_dict(), ensure_ascii=False) + "\n").encode("utf-8"))
                self._read_to = fh.tell()
            self._events.append(event)
        return event


def in_order(events: Iterable[Event]) -> list[Event]:
    """Events in the order they happened."""
    return sorted(events, key=lambda e: (e.created_at, e.id))


def live(events: Iterable[Event]) -> list[Event]:
    """The events that still count: not voids, and not voided by one."""
    events = list(events)
    voided = {e.voids_id for e in events if e.voids_id is not None}
    return [e for e in events if e.event_status != VOID and e.id not in voided]
