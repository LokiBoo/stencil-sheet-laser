from datetime import datetime, timedelta, timezone

import pytest

from shopfloor.events import EventLog
from shopfloor.station import Station
from shopfloor.stations import load_station
from shopfloor.stock import Ledger

CET = timezone(timedelta(hours=1))


class Clock:
    """A clock the test moves on by hand."""

    def __init__(self):
        self.now = datetime(2026, 11, 2, 6, 0, tzinfo=CET)

    def __call__(self, minutes: float = 1) -> datetime:
        self.now += timedelta(minutes=minutes)
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def log(tmp_path):
    return EventLog(tmp_path / "events.jsonl")


@pytest.fixture
def ledger(tmp_path):
    return Ledger(tmp_path / "stock.jsonl")


@pytest.fixture
def laser(log, ledger, clock):
    station = Station("laser", log, ledger)
    station.login("opJana", at=clock())
    return station


@pytest.fixture
def scanning_laser(log, ledger, clock):
    """The laser with the old setting, where every stencil is scanned."""
    station = Station("laser", log, ledger, config={**load_station("laser"), "scan_every_stencil": True})
    station.login("opJana", at=clock())
    return station


@pytest.fixture
def packing(log, ledger, clock):
    station = Station("packing", log, ledger)
    station.login("opEva", at=clock())
    return station


def cut_sheet(laser, clock, sheet_id, travellers, item="sheet-130"):
    """Start a sheet, scan its stencils, press Done and complete it."""
    laser.record("laser.start", sheet_id=sheet_id, payload={"item": item}, at=clock())
    for traveller_id in travellers:
        laser.record("laser.scan", sheet_id=sheet_id, traveller_id=traveller_id, at=clock(0.3))
    laser.record("laser.stencils-scanned", sheet_id=sheet_id, at=clock(0.2))
    return laser.record("laser.complete", sheet_id=sheet_id, at=clock(40))
