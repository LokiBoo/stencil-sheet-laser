"""The status of each stencil and order, from its cuts and pack scans.

A stencil has one state, and an order's status follows from its stencils.
``cuts`` says how the cuts are read from the events.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from .cuts import Question, Stencil, read
from .events import Event
from .orders import OrderLine, order_id

PACKED = "packed"
CUT = "cut"
CUTTING = "cutting"
SCRAPPED = "needs recut"
PACKED_EARLIER = "packed, cut not in this log"
RELEASED = "not cut in this log"

CANCELLED = "cancelled"
NEEDS_A_PERSON = "needs a person"
NEEDS_RECUT = "needs recut"
FINISHED = "finished"
READY_FOR_PACKING = "ready for packing"
NOT_STARTED = RELEASED
IN_PROGRESS = "in progress"


@dataclass(frozen=True)
class StencilStatus:
    """Where one stencil is."""

    traveller_id: str
    state: str
    sheet_id: str | None
    updated_at: datetime | None

    @property
    def order_id(self) -> str:
        return order_id(self.traveller_id)


@dataclass
class Order:
    """One order: its stencils, and what a person has to decide."""

    order_id: str
    status: str
    stencils: list[Stencil] = field(default_factory=list)

    @property
    def questions(self) -> list[Question]:
        return [q for s in self.stencils for q in s.open_questions]


def stencil_state(s: Stencil) -> str:
    usable = s.usable
    if any(c.packed for c in usable):
        return PACKED
    if usable:
        return CUT if usable[-1].ended else CUTTING
    if s.cuts or s.earlier not in (None, "packed"):
        return SCRAPPED
    return PACKED_EARLIER if s.earlier else RELEASED


def stencil_status(s: Stencil) -> StencilStatus:
    cut = (s.usable or s.cuts or [None])[-1]
    times = [e.created_at for _, e in s.notes]
    for c in s.cuts:
        times += [c.at] + [e.created_at for e in (c.because, c.packed) if e]
    return StencilStatus(s.traveller_id, stencil_state(s), cut.sheet_id if cut else None, max(times, default=None))


def stencil_states(events: Iterable[Event], lines: dict[str, OrderLine] | None = None) -> dict[str, StencilStatus]:
    """The status of every stencil, keyed by traveller."""
    return {t: stencil_status(s) for t, s in sorted(read(events, lines).items())}


def order_state(states: Iterable[str]) -> str:
    """An order's status from the states of its stencils, when no question is open."""
    states = set(states)
    if SCRAPPED in states:
        return NEEDS_RECUT
    if not states or states == {RELEASED}:
        return NOT_STARTED
    if states == {PACKED}:
        return FINISHED
    if states <= {PACKED, PACKED_EARLIER}:
        return PACKED_EARLIER
    if states <= {CUT, PACKED, PACKED_EARLIER}:
        return READY_FOR_PACKING
    return IN_PROGRESS


def orders(events: Iterable[Event], lines: dict[str, OrderLine]) -> dict[str, Order]:
    """Every order in the order book, and any number that is not in it."""
    by_order: dict[str, list[Stencil]] = defaultdict(list)
    for traveller_id, s in sorted(read(events, lines).items()):
        by_order[order_id(traveller_id)].append(s)
    result = {}
    for oid, stencils in by_order.items():
        if any(s.open_questions for s in stencils):
            status = NEEDS_A_PERSON
        elif any(s.cancelled for s in stencils):
            status = CANCELLED
        else:
            status = order_state(stencil_state(s) for s in stencils if s.known)
        result[oid] = Order(oid, status, stencils)
    return result
