"""How each stencil of an order was made: every cut, and the record behind each answer.

    uv run python -m shopfloor.trace 2600457
    uv run python -m shopfloor.trace 2600457 --data DIR
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterable
from pathlib import Path

from .cuts import USABLE, Cut, Stencil
from .events import Event
from .orders import OrderLine
from .report import DATA, load
from .status import orders, stencil_state


def source(e: Event) -> str:
    """The record itself: a line of the laser's log, or an event."""
    if e.event_status.startswith("machine."):
        return f"[{e.payload['file']}:{e.payload['line']}]"
    return f"[event {e.id}]"


def engraving(cut: Cut) -> str | None:
    """What the laser engraved: the part's name and the controller's own date."""
    if cut.run is None:
        return None
    day, month, year = cut.source.payload["raw"].split(";")[0].split(".")
    return f"{cut.traveller_id.replace('-', '_')} {day}.{month}.{year[2:]}"


def _said(e: Event) -> str:
    """Who recorded an event and why."""
    why = e.payload.get("reason") or e.payload.get("note") or e.payload.get("answer")
    return f"{e.operator_id or 'unknown'}, {e.created_at:%d.%m. %H:%M}" + (f", {why}" if why else "") + f" {source(e)}"


def _cut(s: Stencil, number: int, neighbours: list[str]) -> list[str]:
    cut = s.cuts[number]
    session = cut.session
    rows = [("Sheet", f"{cut.sheet_id or 'unknown'}, cut {cut.at:%d.%m.%Y %H:%M} {source(cut.source)}")]
    foil = [f"laser {cut.foil_um or 'unknown'} {source(cut.source)}" if cut.run else "laser: no record"]
    foil.append(f"operator {session.foil_um} {source(session.start)}" if session else "operator unknown")
    foil.append(f"ordered {s.line.foil_um} [orders.csv]" if s.line else "ordered unknown")
    rows.append(("Foil, µm", ", ".join(foil)))
    if session:
        end = f"{session.end.operator_id} {source(session.end)}" if session.end else "nobody yet"
        rows.append(("Operator", f"started by {session.start.operator_id} {source(session.start)}, ended by {end}"))
        if session.problem:
            solved = session.end is not None and session.end.payload.get("problem_solved")
            said = f"; {session.end.operator_id} said solved {source(session.end)}" if solved else ""
            rows.append(("Problem", f"reported on the sheet by {_said(session.problem)}{said}"))
    else:
        rows.append(("Operator", "unknown, the sheet was not started at the tablet"))
    code = cut.source.payload.get("code")
    rows.append(("Warnings", f"{code} {cut.source.payload.get('message', '')} {source(cut.source)}" if code else "none"))
    outcome = cut.outcome if cut.because is None else f"{cut.outcome}: {_said(cut.because)}"
    waiting = [q.name for q in s.open_questions if cut.outcome == USABLE and q.sheet_id == cut.sheet_id]
    rows.append(("Outcome", outcome + (f", open: {', '.join(waiting)}" if waiting else "")))
    if number:
        rows.append(("Replaces", f"cut {number} on {s.cuts[number - 1].sheet_id}"))
    if cut.packed:
        inferred = ", inferred: the only good cut waiting then" if len(s.cuts) > 1 else ""
        rows.append(("Packed", _said(cut.packed) + inferred))
    else:
        rows.append(("Packed", "no scan matched"))
    mark = engraving(cut)
    if mark:
        same = [str(n + 1) for n, c in enumerate(s.cuts) if c is not cut and engraving(c) == mark]
        warn = f" - SAME AS CUT {', '.join(same)}, so it cannot tell them apart" if same else ""
        rows.append(("Engraving", f"{mark}{warn}"))
    rows.append(("Same run", ", ".join(neighbours) or "nothing else"))
    return [f"  Cut {number + 1}"] + [f"    {name:<10} {value}" for name, value in rows]


def render(events: Iterable[Event], lines: dict[str, OrderLine], order_id: str) -> str | None:
    every = orders(events, lines)
    order = every.get(order_id)
    if order is None:
        return None
    cuts = [c for o in every.values() for s in o.stencils for c in s.cuts]
    customer = next((s.line.customer for s in order.stencils if s.line), "not in the order book")
    out = [f"{order_id}  {customer}  {order.status}"]
    for s in order.stencils:
        planned = f"ordered {s.line.foil_um} µm, planned on {s.line.sheet_id}" if s.line else "not in the order book"
        out += ["", f"{s.traveller_id}  {stencil_state(s) if s.known else 'unknown number'}  ({planned})"]
        for n, cut in enumerate(s.cuts):
            group = cut.run or cut.session
            others = [c for c in cuts if (c.run or c.session) is group and c is not cut]
            out += _cut(s, n, [_neighbour(c, lines) for c in others])
        if not s.cuts:
            out.append("  No cut in this log.")
        if s.cancelled:
            out.append(f"  Cancelled: {_said(s.cancelled)}")
        out += [f"  Record: {text}: {_said(e)}" for text, e in s.notes]
        for q in s.questions:
            if q.answer is None:
                out.append(f"  OPEN {q.name}, {q.who}: {q.text}")
            else:
                note = q.answer.payload.get("note")
                out.append(
                    f"  Answered {q.name}: {q.answer.payload['answer']}{f', {note}' if note else ''}, "
                    f"by {q.answer.operator_id} {source(q.answer)}"
                )
    return "\n".join(out)


def _neighbour(cut: Cut, lines: dict[str, OrderLine]) -> str:
    line = lines.get(cut.traveller_id)
    return f"{cut.traveller_id} ({line.customer if line else 'unknown'})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m shopfloor.trace", description=__doc__.splitlines()[0])
    parser.add_argument("order")
    parser.add_argument("--data", type=Path, default=DATA, help="folder with events.jsonl, orders.csv and laser/")
    args = parser.parse_args(argv)
    text = render(*load(args.data), args.order)
    if text is None:
        print(f"No order {args.order} in {args.data}.", file=sys.stderr)
        return 1
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
