"""Record a decision from the office: a cancellation, or the answer to an open question.

    uv run python -m shopfloor.decide 2600470 cancelled ok --by Hana
    uv run python -m shopfloor.decide 2600449-01 first-cut bad --cut PL2600121 --by Radek
    uv run python -m shopfloor.decide PL2600119 sheet-problem ok --by Radek --note "checked on the rack"

The report prints each open question's name in brackets. The latest answer counts.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from .cuts import ANSWERS, CANCELLED, DECISION, QUESTIONS, Stencil, read
from .events import EventLog
from .laser import TIMEZONE, with_laser
from .orders import load_order_lines, order_id
from .report import DATA
from .station import BADGE_PREFIX, Station, StationError
from .stock import Ledger


def _subjects(stencils: dict[str, Stencil], subject: str, question: str, answer: str, cut: str | None) -> list[dict]:
    """The events to write, one per stencil or one for a sheet. Raises ValueError if the answer does not fit."""
    if subject.startswith("PL"):
        if question != "sheet-problem" or answer != "ok":
            raise ValueError("A sheet only takes: sheet-problem ok. Name the stencil for anything else.")
        if not any(q.name == question and q.sheet_id == subject for s in stencils.values() for q in s.questions):
            raise ValueError(f"{subject} has no sheet-problem question.")
        return [{"sheet_id": subject}]
    named = [s for t, s in stencils.items() if subject in (t, order_id(t))]
    if not named:
        raise ValueError(f"No order or stencil {subject}.")
    if question == CANCELLED:
        if answer != "ok" or subject != order_id(subject):
            raise ValueError("Cancel a whole order, with: ORDER cancelled ok.")
        return [{"traveller_id": s.traveller_id} for s in named if s.line]
    if question == "first-cut" and (answer == "ok" or cut is None):
        raise ValueError("first-cut takes bad or spare, and --cut with the sheet of that cut.")
    asked = [(s, [q for q in s.questions if q.name == question]) for s in named]
    asked = [(s, qs) for s, qs in asked if qs]
    # A bad or spare answer to a question about two cuts also removes the question, so it may be answered again.
    asked = asked or [(s, []) for s in named if any(c.because and c.because.payload.get("question") == question for c in s.cuts)]
    if not asked:
        names = sorted({q.name for s in named for q in s.open_questions})
        raise ValueError(f"{subject} has no {question} question. Open: {', '.join(names) or 'none'}.")
    if len(asked) > 1 and answer != "ok":
        raise ValueError(f"Name the stencil that is {answer}: {', '.join(s.traveller_id for s, _ in asked)}.")
    rows = []
    for s, questions in asked:
        sheet_id = cut or next((q.sheet_id for q in questions if q.sheet_id), None)
        if cut and cut not in [c.sheet_id for c in s.cuts]:
            raise ValueError(f"{s.traveller_id} was not cut on {cut}.")
        rows.append({"traveller_id": s.traveller_id, "payload": {"cut": sheet_id} if sheet_id else {}})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shopfloor.decide", description=__doc__.splitlines()[0])
    parser.add_argument("subject", help="an order, a stencil or a sheet")
    parser.add_argument("question", choices=[CANCELLED, *QUESTIONS])
    parser.add_argument("answer", choices=ANSWERS)
    parser.add_argument("--cut", help="the sheet of the cut the answer is about")
    parser.add_argument("--by", required=True, help="who decided")
    parser.add_argument("--note")
    parser.add_argument("--data", type=Path, default=DATA, help="folder with events.jsonl, orders.csv and laser/")
    args = parser.parse_args(argv)
    log = EventLog(args.data / "events.jsonl")
    lines = load_order_lines(args.data / "orders.csv")
    now = datetime.now(TIMEZONE).replace(microsecond=0)
    with log.locked():
        try:
            stencils = read(with_laser(log, args.data / "laser"), lines)
            rows = _subjects(stencils, args.subject, args.question, args.answer, args.cut)
            office = Station("office", log, Ledger(args.data / "stock.jsonl"))
            office.login(BADGE_PREFIX + args.by, at=now)
            for row in rows:
                payload = {"question": args.question, "answer": args.answer, **row.pop("payload", {})}
                if args.note:
                    payload["note"] = args.note
                event = office.record(DECISION, at=now, payload=payload, **row)
                print(f"Event {event.id}: {event.traveller_id or event.sheet_id} {args.question} {args.answer}, by {args.by}.")
            office.logout(at=now)
        except (ValueError, StationError) as err:
            print(err, file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
