"""One sheet with five orders, one stencil cut badly and recut the next day.

    uv run python -m shopfloor.walkthrough              # in a temporary folder
    uv run python -m shopfloor.walkthrough --keep DIR   # and keep the folder, for report and trace

The operators' scans go through the station service and the laser's lines
through the log reader, as they would on the floor.
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from . import laser, report, trace
from .events import EventLog
from .station import Station
from .stock import Ledger

CUSTOMERS = ("Alfa", "Beta", "Gama", "Delta", "Omega")
ORDERS = [f"26009{n:02}" for n in range(1, 6)]
BAD = f"{ORDERS[2]}-01"


def at(day: int, clock: str) -> datetime:
    return datetime.fromisoformat(f"2026-12-{day:02} {clock}").replace(tzinfo=laser.TIMEZONE)


def write_log(folder: Path, day: int, sheet: str, lines: list[tuple[str, str, str]]) -> None:
    """The controller's file for one day: (time, event, part) in its own format."""
    rows = [";".join(laser.COLUMNS)]
    for clock, event, part in lines:
        rows.append(f"{day:02}.12.2026;{clock};obsluha;{event};{sheet}.nst;{part};SS_0130_STD;0,13;;;;")
    path = folder / "laser" / f"JOBLOG_202612{day:02}.csv"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(("\r\n".join(rows) + "\r\n").encode(laser.ENCODING))


def run(folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise SystemExit(f"{folder} is not empty.")
    rows = ["order,line,traveller,customer,foil_um,due,released,sheet"]
    rows += [
        f"{o},01,{o}-01,{c},130,2026-12-04,2026-11-30T06:00:00+01:00,PL2600901" for o, c in zip(ORDERS, CUSTOMERS)
    ]
    (folder / "orders.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")
    log = EventLog(folder / "events.jsonl")
    ledger = Ledger(folder / "stock.jsonl")
    at_laser, packing = Station("laser", log, ledger), Station("packing", log, ledger)

    def show(title: str) -> None:
        print(f"\n=== {title}\n")
        print(report.render(report.build(*report.load(folder))))

    # Tuesday: five orders on one sheet. The third lifts while it is being cut.
    parts = [f"{o}_01" for o in ORDERS]
    done = [(f"07:{10 * n:02}:00", "PART_DONE", p) for n, p in enumerate(parts, start=1)]
    write_log(folder, 1, "PL2600901", [("07:00:00", "JOB_START", ""), *done, ("07:55:00", "JOB_END", "")])
    at_laser.login("opJana", at=at(1, "06:58:00"))
    at_laser.record("laser.start", sheet_id="PL2600901", payload={"item": "sheet-130"}, at=at(1, "06:58:20"))
    at_laser.logout(at=at(1, "07:03:20"), reason="idle")
    at_laser.login("opJana", at=at(1, "07:25:00"))
    at_laser.record(
        "laser.scrap", traveller_id=BAD, sheet_id="PL2600901", payload={"reason": "Sheet flex"}, at=at(1, "07:25:20")
    )
    at_laser.logout(at=at(1, "07:30:20"), reason="idle")
    at_laser.login("opJana", at=at(1, "07:56:00"))
    at_laser.record("laser.complete", sheet_id="PL2600901", at=at(1, "07:56:15"))
    at_laser.logout(at=at(1, "08:01:15"), reason="idle")
    show("The planner, Tuesday 08:00: four can be packed, one needs a recut")

    # Wednesday: the four good ones are packed, and the bad one is added to another sheet at the controller.
    packing.login("opEva", at=at(2, "07:00:00"))
    for n, o in enumerate(ORDERS):
        if f"{o}-01" != BAD:
            packing.record("packing.pack", traveller_id=f"{o}-01", at=at(2, f"07:0{n + 1}:00"))
    part = BAD.replace("-", "_")
    recut = [("09:00:00", "NEST_EDIT", part), ("09:01:00", "JOB_START", ""), ("09:08:00", "PART_DONE", part)]
    write_log(folder, 2, "PL2600902", [*recut, ("09:12:00", "JOB_END", "")])
    at_laser.login("opPetr", at=at(2, "08:59:00"))
    at_laser.record("laser.start", sheet_id="PL2600902", payload={"item": "sheet-130"}, at=at(2, "08:59:20"))
    at_laser.logout(at=at(2, "09:04:20"), reason="idle")
    at_laser.login("opPetr", at=at(2, "09:13:00"))
    at_laser.record("laser.complete", sheet_id="PL2600902", at=at(2, "09:13:15"))
    packing.record("packing.pack", traveller_id=BAD, at=at(2, "13:00:00"))
    show("The planner, Wednesday 13:00: all five are finished")

    print(f"\n=== Quality, a year later: how was {BAD} made?\n")
    print(trace.render(*report.load(folder), BAD.split("-")[0]))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shopfloor.walkthrough", description=__doc__.splitlines()[0])
    parser.add_argument("--keep", type=Path, help="an empty or new folder to keep the walkthrough's data in")
    args = parser.parse_args(argv)
    if args.keep:
        run(args.keep)
    else:
        with tempfile.TemporaryDirectory() as folder:
            run(Path(folder))
    return 0


if __name__ == "__main__":
    sys.exit(main())
