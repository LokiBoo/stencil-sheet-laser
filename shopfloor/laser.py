"""The laser's own job log, read into events beside the operators' scans.

    uv run python -m shopfloor.laser               # append new laser lines to data/events.jsonl
    uv run python -m shopfloor.laser --log DIR     # read the log from another folder, such as the share

The controller writes one file a day and one line per event. Reading the same
lines again adds nothing, also from a later copy of a file. A line that cannot
be read becomes a ``machine.unread`` event, so it is counted and never lost.

An event keeps the laser's own time. ``on_shop_time`` corrects it for a clock
that was wrong, because that is known only once the clock has been changed.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from .events import Event, EventLog

DATA = Path(__file__).resolve().parent.parent / "data"

# This laser's configuration.
MACHINE = "LASER01"
ENCODING = "cp1250"
TIMEZONE = ZoneInfo("Europe/Prague")
TIME_FORMAT = "%d.%m.%Y %H:%M:%S"
COLUMNS = "Date;Time;User;Event;Job;Part;ParamSet;Thickness_mm;Apertures;CutTime_s;Code;Message".split(";")
SHEET = re.compile(r"PL\d{7}", re.IGNORECASE)
PART = re.compile(r"(\d{7})_(\d{2})")
CLOCK_CHANGE = re.compile(r"from (\S+ \S+) to (\S+ \S+)")
IGNORED_JOBS = ("KALIBRACE",)

JOB_LOADED = "machine.job-loaded"
NEST_EDITED = "machine.nest-edited"
JOB_STARTED = "machine.job-started"
PART_DONE = "machine.part-done"
JOB_ENDED = "machine.job-ended"
JOB_ABORTED = "machine.job-aborted"
CONTROLLER_STARTED = "machine.controller-started"
CLOCK_CHANGED = "machine.clock-changed"
UNREAD = "machine.unread"

STATUSES = {
    "JOB_LOAD": JOB_LOADED,
    "NEST_EDIT": NEST_EDITED,
    "JOB_START": JOB_STARTED,
    "PART_DONE": PART_DONE,
    "JOB_END": JOB_ENDED,
    "JOB_ABORT": JOB_ABORTED,
    "SYS_START": CONTROLLER_STARTED,
    "SYS_TIME": CLOCK_CHANGED,
}


@dataclass
class _File:
    """One log file: its complete lines, and what follows the last newline."""

    name: str
    modified: datetime
    lines: list[str]
    tail: str

    @property
    def day(self) -> str:
        """The date of the first line that has one, to put files in order."""
        for line in self.lines:
            try:
                return _time(line.split(";")).date().isoformat()
            except (ValueError, IndexError):
                continue
        return self.modified.date().isoformat()


def _time(fields: list[str]) -> datetime:
    return datetime.strptime(f"{fields[0]} {fields[1]}", TIME_FORMAT).replace(tzinfo=TIMEZONE)


def _load(path: Path) -> _File:
    text = path.read_bytes().decode(ENCODING, errors="backslashreplace")
    *lines, tail = text.split("\n")
    modified = datetime.fromtimestamp(path.stat().st_mtime, TIMEZONE)
    return _File(path.name, modified, [line.rstrip("\r") for line in lines], tail)


def _parse(line: str) -> dict | None:
    """One line as event fields, or None for a job we ignore. Raises ValueError if it cannot be read."""
    fields = line.split(";")
    if len(fields) != len(COLUMNS):
        raise ValueError(f"{len(fields)} columns, expected {len(COLUMNS)}")
    row = dict(zip(COLUMNS, fields))
    created_at = _time(fields)
    job = row["Job"].removesuffix(".nst")
    if job.upper() in IGNORED_JOBS:
        return None
    if row["Event"] not in STATUSES:
        raise ValueError(f'unknown event "{row["Event"]}"')
    event_status = STATUSES[row["Event"]]

    traveller_id = None
    if row["Part"]:
        part = PART.fullmatch(row["Part"])
        if part is None:
            raise ValueError(f'part "{row["Part"]}" is not a traveller')
        traveller_id = f"{part[1]}-{part[2]}"
    elif event_status in (PART_DONE, NEST_EDITED):
        raise ValueError("no part name")

    payload = {"job": job, "code": row["Code"], "message": row["Message"]}
    payload = {key: value for key, value in payload.items() if value}
    if row["Thickness_mm"]:
        payload["foil_um"] = round(float(row["Thickness_mm"].replace(",", ".")) * 1000)
    if event_status == CLOCK_CHANGED:
        change = CLOCK_CHANGE.search(row["Message"])
        if change is None:
            raise ValueError("clock change without its two times")
        before, after = (datetime.strptime(t, TIME_FORMAT) for t in change.groups())
        payload["fast_by_s"] = int((before - after).total_seconds())

    sheet = SHEET.search(job)
    return {
        "created_at": created_at,
        "event_status": event_status,
        "traveller_id": traveller_id,
        "sheet_id": sheet[0].upper() if sheet else None,
        "payload": payload,
    }


def _key(station_id: str, payload: dict) -> tuple:
    """What makes a line the same line: its machine, content and occurrence in its file."""
    return station_id, payload["raw"], payload["occurrence"]


def new_rows(events: Iterable[Event], folder: Path) -> list[dict]:
    """The lines in the log folder that are not events yet, as fields for EventLog.append()."""
    seen = {_key(e.station_id, e.payload) for e in events if e.event_status.startswith("machine.")}
    files = sorted((_load(path) for path in folder.glob("*.csv")), key=lambda f: (f.day, f.name))
    complete = [line for file in files for line in file.lines]
    rows = []
    for file in files:
        lines = list(file.lines)
        # The laser may still be writing the last line. Once a later day has
        # begun it will not be finished, unless another copy has it whole.
        if file.tail and file.day < files[-1].day and not any(line.startswith(file.tail) for line in complete):
            lines.append(file.tail)
        occurrences: Counter[str] = Counter()
        latest = None
        for number, line in enumerate(lines, start=1):
            if not line.strip() or line.split(";") == COLUMNS:
                continue
            occurrences[line] += 1
            try:
                row = _parse(line)
            except ValueError as err:
                row = {"created_at": latest or file.modified, "event_status": UNREAD, "payload": {"error": str(err)}}
            if row is None:
                continue
            latest = row["created_at"]
            row["station_id"] = MACHINE
            row["payload"] |= {"file": file.name, "line": number, "raw": line, "occurrence": occurrences[line]}
            key = _key(MACHINE, row["payload"])
            if key not in seen:
                seen.add(key)
                rows.append(row)
    return rows


def with_laser(events: Iterable[Event], folder: Path) -> list[Event]:
    """The events and the laser's new lines together, without writing anything."""
    events = list(events)
    next_id = max((e.id for e in events), default=0) + 1
    return events + [Event(id=i, **row) for i, row in enumerate(new_rows(events, folder), start=next_id)]


def on_shop_time(events: Iterable[Event]) -> list[Event]:
    """The events with the laser's times corrected.

    A clock change says how wrong the clock was. That holds for every line
    before it, back to the previous change. Lines are taken in the order the
    laser wrote them, by day and line number, since its times repeat when the
    clock is set back.
    """
    events = list(events)
    machine = [e for e in events if e.event_status.startswith("machine.")]
    machine.sort(key=lambda e: (e.created_at.date(), e.payload["line"]))
    fast_by: dict[str, int] = defaultdict(int)
    corrected = {}
    for e in reversed(machine):
        if e.event_status == CLOCK_CHANGED:
            fast_by[e.station_id] = e.payload["fast_by_s"]
        else:
            corrected[e.id] = replace(e, created_at=e.created_at - timedelta(seconds=fast_by[e.station_id]))
    return [corrected.get(e.id, e) for e in events]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shopfloor.laser", description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=DATA, help="folder with events.jsonl")
    parser.add_argument("--log", type=Path, help="the laser's log folder (default: laser/ in the data folder)")
    args = parser.parse_args(argv)
    folder = args.log or args.data / "laser"
    if not folder.is_dir():
        print(f"Cannot read the laser's log: {folder} is not there. Nothing was added.", file=sys.stderr)
        return 1
    log = EventLog(args.data / "events.jsonl")
    with log.locked():
        added = [log.append(**row) for row in new_rows(log, folder)]
    unread = [e for e in added if e.event_status == UNREAD]
    print(f"{len(added)} new laser lines, {len(unread)} of them could not be read.")
    for e in unread:
        print(f"  {e.payload['file']}:{e.payload['line']}: {e.payload['error']}: {e.payload['raw']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
