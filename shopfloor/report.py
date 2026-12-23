"""What the planner sees: every order, where its stencils are and who has to act.

    uv run python -m shopfloor.report              # the week in data/
    uv run python -m shopfloor.report --json       # the same rows as JSON
    uv run python -m shopfloor.report --data DIR   # another folder laid out like data/
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from .events import Event, EventLog
from .laser import UNREAD, with_laser
from .orders import OrderLine, load_order_lines
from .status import SCRAPPED, orders, stencil_status

DATA = Path(__file__).resolve().parent.parent / "data"


def load(data: Path) -> tuple[list[Event], dict[str, OrderLine]]:
    """The events with the laser's log, and the order book, of a data folder. Writes nothing."""
    events = with_laser(EventLog(data / "events.jsonl"), data / "laser")
    return events, load_order_lines(data / "orders.csv")


def build(events: Iterable[Event], lines: dict[str, OrderLine]) -> list[dict]:
    """One row per order, earliest due first."""
    rows = []
    for order in orders(events, lines).values():
        known = [s.line for s in order.stencils if s.line]
        states = [stencil_status(s) for s in order.stencils if s.known]
        rows.append(
            {
                "order": order.order_id,
                "customer": known[0].customer if known else None,
                "due": known[0].due.isoformat() if known else None,
                "status": order.status,
                "stencils": [
                    {
                        "traveller": s.traveller_id,
                        "sheet": s.sheet_id,
                        "state": s.state,
                        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
                    }
                    for s in states
                ],
                "questions": [
                    {"traveller": q.traveller_id, "question": q.name, "who": q.who, "text": q.text}
                    for q in order.questions
                ],
            }
        )
    rows.sort(key=lambda r: (r["due"] or "9999-12-31", r["order"]))
    return rows


def render(rows: list[dict]) -> str:
    """The rows as the planner's table, with who has to act under each order."""
    out = [f"{'Due':<7} {'Order':<8} {'Customer':<20} {'Status':<28} Stencils"]
    for r in rows:
        due = r["due"][8:10] + "." + r["due"][5:7] + "." if r["due"] else "?"
        stencils = ", ".join(f"-{s['traveller'].split('-', 1)[-1]} {s['state']}" for s in r["stencils"])
        out.append(f"{due:<7} {r['order']:<8} {(r['customer'] or '?'):<20} {r['status']:<28} {stencils}")
        for q in r["questions"]:
            out.append(f"{'':<16} > {q['who']}: -{q['traveller'].split('-', 1)[-1]} {q['text']} [{q['question']}]")
        if r["status"] != "cancelled":
            for s in r["stencils"]:
                if s["state"] == SCRAPPED:
                    out.append(f"{'':<16} > Laser: recut -{s['traveller'].split('-', 1)[-1]}")
    counts = Counter(r["status"] for r in rows)
    out.append("")
    out.append(f"{len(rows)} orders. " + ", ".join(f"{n} {status}" for status, n in sorted(counts.items())) + ".")
    return "\n".join(out)


def laser_line(events: Iterable[Event]) -> str:
    """How far the laser's log goes. It cannot tell a dead link from an idle laser."""
    machine = [e for e in events if e.event_status.startswith("machine.")]
    if not machine:
        return "No laser log."
    unread = sum(e.event_status == UNREAD for e in machine)
    last = max(e.created_at for e in machine)
    return f"Last laser line {last:%d.%m. %H:%M}. {unread} laser lines could not be read."


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shopfloor.report", description=__doc__.splitlines()[0])
    parser.add_argument("--data", type=Path, default=DATA, help="folder with events.jsonl, orders.csv and laser/")
    parser.add_argument("--json", action="store_true", help="print the rows as JSON")
    args = parser.parse_args(argv)
    events, lines = load(args.data)
    rows = build(events, lines)
    if args.json:
        print(json.dumps({"orders": rows}, indent=2, ensure_ascii=False))
    else:
        print(render(rows))
        print(laser_line(events))
    return 0


if __name__ == "__main__":
    sys.exit(main())
