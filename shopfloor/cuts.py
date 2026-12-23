"""Every cut of every stencil, and what became of it.

The laser says what was cut, the operator says what was bad and packing says
what was packed. ``read`` walks the events in order and gives, for each
stencil, its cuts, its pack scans and the questions only a person can answer.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime

from . import laser
from .events import Event, in_order, live
from .orders import OrderLine

USABLE = "usable"
BAD = "bad"
SUPERSEDED = "superseded"
SPARE = "spare"

DECISION = "office.decision"
CANCELLED = "cancelled"
ANSWERS = ("ok", BAD, SPARE)
# Each question: who answers it, and what they are asked.
QUESTIONS = {
    "first-cut": ("Whoever ran the first cut", "cut more than once, and the earlier cut was never judged: bad or spare?"),
    "sheet-problem": ("Shift lead", "a problem was reported on the sheet and never closed: is this stencil good?"),
    "number": ("Shift lead", "this number is not in the order book: which stencil is it?"),
    "foil": ("Engineering", "the foil on record differs from the order: accept it?"),
    "warning": ("Quality", "cut with a laser warning: may it ship?"),
    "bill": ("Planner + sales", "two good stencils for one line: bill one or two?"),
    "revision": ("CAM", "recut after a customer change: was the new drawing used?"),
    "cancelled-cut": ("Planner + sales", "cut, but the order is cancelled: bill, scrap or keep?"),
    "unclear": ("Shift lead", "the records do not fit together"),
}


@dataclass(eq=False)
class Session:
    """One sheet at the tablet, from Start to Complete or Scrap sheet."""

    sheet_id: str
    start: Event
    end: Event | None = None
    problem: Event | None = None

    @property
    def foil_um(self) -> int | None:
        """The foil the operator picked."""
        item = self.start.payload.get("item")
        return int(item.removeprefix("sheet-")) if item else None

    @property
    def scrapped(self) -> bool:
        return self.end is not None and self.end.event_status == "laser.scrap-sheet"


@dataclass(eq=False)
class Run:
    """One run of a nest at the laser."""

    sheet_id: str | None
    job: str | None
    started_at: datetime
    session: Session | None
    # False when the log begins in the middle of the run.
    whole: bool = True
    ended_at: datetime | None = None
    aborted: bool = False


@dataclass(eq=False)
class Cut:
    """One stencil cut once."""

    traveller_id: str
    sheet_id: str | None
    at: datetime
    source: Event
    session: Session | None
    run: Run | None = None
    outcome: str = USABLE
    because: Event | None = None
    packed: Event | None = None

    @property
    def foil_um(self) -> int | None:
        """The foil in the laser's settings."""
        return self.source.payload.get("foil_um")

    @property
    def ended(self) -> bool:
        if self.run is not None:
            return self.run.ended_at is not None
        return self.session.end is not None

    def reject(self, outcome: str, because: Event) -> None:
        if self.outcome == USABLE:
            self.outcome, self.because = outcome, because


@dataclass
class Question:
    """Something a person has to decide about one stencil."""

    name: str
    traveller_id: str
    raised_at: datetime
    sheet_id: str | None = None
    detail: str = ""
    answer: Event | None = None

    @property
    def who(self) -> str:
        return QUESTIONS[self.name][0]

    @property
    def text(self) -> str:
        return QUESTIONS[self.name][1] + (f" ({self.detail})" if self.detail else "")


@dataclass
class Stencil:
    traveller_id: str
    line: OrderLine | None
    known: bool = True
    cuts: list[Cut] = field(default_factory=list)
    # What the records say about a cut that is not in this log: "packed", bad or superseded.
    earlier: str | None = None
    questions: list[Question] = field(default_factory=list)
    # Records about this stencil that belong to no cut, and why.
    notes: list[tuple[str, Event]] = field(default_factory=list)
    cancelled: Event | None = None

    @property
    def usable(self) -> list[Cut]:
        return [c for c in self.cuts if c.outcome == USABLE]

    @property
    def open_questions(self) -> list[Question]:
        return [q for q in self.questions if q.answer is None]


def read(events: Iterable[Event], lines: dict[str, OrderLine] | None = None) -> dict[str, Stencil]:
    """Every stencil in the order book or in the events. Without an order book, every number is taken as known."""
    return _Reader(events, lines).stencils


class _Reader:
    def __init__(self, events: Iterable[Event], lines: dict[str, OrderLine] | None):
        self.events = in_order(live(laser.on_shop_time(events)))
        self.lines = lines
        self.stencils: dict[str, Stencil] = {t: Stencil(t, line) for t, line in (lines or {}).items()}
        self.sessions: list[Session] = []
        self.runs: list[Run] = []
        self.answers = self._answers()
        self._read_cuts()
        self._judge()
        self._ask()

    def stencil(self, traveller_id: str) -> Stencil:
        if traveller_id not in self.stencils:
            self.stencils[traveller_id] = Stencil(traveller_id, None, known=self.lines is None)
        return self.stencils[traveller_id]

    # What was cut.

    def _read_cuts(self) -> None:
        open_sessions: dict[str, Session] = {}
        latest: dict[str, Session] = {}
        scans: list[tuple[Session, Event]] = []
        run: Run | None = None
        for e in self.events:
            status, sheet_id = e.event_status, e.sheet_id
            if status == "laser.start":
                latest[sheet_id] = open_sessions[sheet_id] = Session(sheet_id, e)
                self.sessions.append(latest[sheet_id])
            elif status in ("laser.complete", "laser.scrap-sheet"):
                session = open_sessions.pop(sheet_id, None)
                if session is not None:
                    session.end = e
                    if run is not None and run.session is session:
                        run.ended_at = e.created_at
            elif status == "laser.problem" and e.traveller_id is None:
                if sheet_id in latest:
                    latest[sheet_id].problem = e
            elif status == "laser.scan":
                self.stencil(e.traveller_id)
                if sheet_id in open_sessions:
                    scans.append((open_sessions[sheet_id], e))
            elif status in (laser.JOB_STARTED, laser.JOB_ENDED, laser.JOB_ABORTED, laser.CONTROLLER_STARTED):
                if run is not None:
                    run.ended_at = e.created_at
                    run.aborted = status != laser.JOB_ENDED
                run = None
                if status == laser.JOB_STARTED:
                    run = Run(sheet_id, e.payload.get("job"), e.created_at, open_sessions.get(sheet_id))
                    self.runs.append(run)
            elif status == laser.PART_DONE:
                if run is None or run.job != e.payload.get("job"):
                    run = Run(sheet_id, e.payload.get("job"), e.created_at, open_sessions.get(sheet_id), whole=False)
                    self.runs.append(run)
                cut = Cut(e.traveller_id, sheet_id, e.created_at, e, run.session, run)
                self.stencil(e.traveller_id).cuts.append(cut)
        # Where the laser reported no run, the operators' scans are the only record.
        reported = {id(r.session) for r in self.runs}
        for session, e in scans:
            if id(session) not in reported:
                self.stencil(e.traveller_id).cuts.append(Cut(e.traveller_id, e.sheet_id, e.created_at, e, session))
        for s in self.stencils.values():
            s.cuts.sort(key=lambda c: c.at)

    # What became of it.

    def _answers(self) -> dict[tuple[str, str], list[Event]]:
        """The office's answers by stencil or sheet, and question."""
        answers = defaultdict(list)
        for e in self.events:
            if e.event_status == DECISION:
                answers[e.traveller_id or e.sheet_id, e.payload["question"]].append(e)
        return answers

    def _judge(self) -> None:
        # An answer says what was already true, so it comes before the pack scans are matched.
        for (subject, question), given in self.answers.items():
            if question == CANCELLED:
                self.stencil(subject).cancelled = given[-1]
                continue
            by_sheet = {e.payload.get("cut"): e for e in given}
            for sheet_id, e in by_sheet.items():
                if e.traveller_id is None or e.payload["answer"] not in (BAD, SPARE):
                    continue
                cuts = [c for c in self.stencil(subject).cuts if c.at <= e.created_at and sheet_id in (None, c.sheet_id)]
                if cuts:
                    cuts[-1].reject(e.payload["answer"], e)
        for e in self.events:
            if e.event_status == "laser.scrap-sheet":
                for s in self.stencils.values():
                    for c in s.cuts:
                        if c.session is not None and c.session.end is e:
                            c.reject(BAD, e)
            elif e.traveller_id is not None:
                self._apply(e, self.stencil(e.traveller_id))

    def _apply(self, e: Event, s: Stencil) -> None:
        status, reason = e.event_status, e.payload.get("reason")
        before = [c for c in s.cuts if c.at <= e.created_at]
        if status == "packing.pack":
            self._pack(e, s, before)
        elif status == "laser.scrap":
            self._scrap(e, s, before)
        elif (status == "packing.problem" and reason == "Damaged") or (
            status == "laser.restart" and e.payload.get("previous") == "scrap"
        ):
            if before:
                before[-1].reject(BAD, e)
            else:
                self._unmatched(e, s, BAD)
        elif status == "laser.restart" and reason == "Customer change":
            for c in before:
                c.reject(SUPERSEDED, e)
            if not before:
                self._unmatched(e, s, SUPERSEDED)
        elif status in ("laser.restart", "laser.problem", "packing.problem"):
            s.notes.append((f"{_label(e)}: {reason or 'no reason given'}", e))
            self._raise(s, "unclear", e.created_at, before[-1] if before else None, f"{_label(e)}: {reason}")

    def _scrap(self, e: Event, s: Stencil, before: list[Cut]) -> None:
        """A scrap during a run is about that run's cut, also when the laser reports the cut later."""
        during = [
            r
            for r in self.runs
            if r.sheet_id == e.sheet_id
            and r.started_at <= e.created_at
            and (r.ended_at is None or e.created_at <= r.ended_at)
        ]
        cuts = [c for c in s.cuts if c.run in during] if during else []
        if not cuts and during and (during[-1].ended_at is None or during[-1].aborted):
            s.notes.append(("scrapped before the laser reported it cut", e))
            return
        cuts = cuts or [c for c in before if e.sheet_id in (None, c.sheet_id)]
        if cuts:
            cuts[-1].reject(BAD, e)
        else:
            self._unmatched(e, s, BAD)

    def _pack(self, e: Event, s: Stencil, before: list[Cut]) -> None:
        # A stencil that was packed is no longer waiting for the packing problem before it.
        s.questions = [q for q in s.questions if not q.detail.startswith("packing problem")]
        usable = [c for c in before if c.outcome == USABLE]
        waiting = [c for c in usable if c.packed is None]
        if not s.known:
            s.notes.append(("packed under this number", e))
        elif len(waiting) == 1:
            waiting[0].packed = e
        elif waiting:
            s.notes.append(("packed, but more than one cut fits", e))
        elif usable or s.earlier == "packed":
            s.notes.append(("packed again, a duplicate scan", e))
        elif any(c.because.event_status == DECISION and c.because.created_at > e.created_at for c in before):
            s.notes.append(("packed, and rejected by the office afterwards", e))
        elif before or s.earlier:
            self._raise(s, "unclear", e.created_at, None, "packed, but no good cut is on record")
            s.notes.append(("packed, but no good cut is on record", e))
        else:
            self._unmatched(e, s, "packed")

    def _unmatched(self, e: Event, s: Stencil, meaning: str) -> None:
        """A record about a cut that is not in this log, or that should be and is not."""
        s.notes.append((f"{_label(e)}, cut not in this log", e))
        runs = [r for r in self.runs if s.line is not None and r.sheet_id == s.line.sheet_id]
        if not runs:
            s.earlier = meaning
        elif all(r.ended_at for r in runs):
            q = self._raise(s, "unclear", e.created_at, None, f"{_label(e)}, but its sheet ran without cutting it")
            answer = q.answer.payload["answer"] if q.answer else None
            if answer == BAD or (answer == "ok" and meaning == "packed"):
                s.earlier = BAD if answer == BAD else meaning

    # What a person has to decide.

    def _raise(self, s: Stencil, name: str, at: datetime, cut: Cut | None = None, detail: str = "") -> Question:
        sheet_id = cut.sheet_id if cut else None
        q = Question(name, s.traveller_id, at, sheet_id, detail)
        given = self.answers.get((s.traveller_id, name), []) + self.answers.get((sheet_id, name), [])
        for e in in_order(given):
            if e.created_at >= at and e.payload.get("cut") in (None, sheet_id):
                q.answer = e
        s.questions.append(q)
        return q

    def _ask(self) -> None:
        for s in self.stencils.values():
            if s.cancelled is not None:
                s.questions = []
                if s.usable or s.earlier == "packed":
                    at = max([s.cancelled.created_at] + [c.at for c in s.usable])
                    self._raise(s, "cancelled-cut", at)
                continue
            if not s.known:
                at = max(e.created_at for e in self.events if e.traveller_id == s.traveller_id and e.event_status != DECISION)
                s.questions = []
                self._raise(s, "number", at)
                continue
            self._ask_about_cuts(s)
            # A question about a cut goes away with the cut.
            gone = {c.sheet_id for c in s.cuts} - {c.sheet_id for c in s.usable}
            s.questions = [q for q in s.questions if q.answer or q.sheet_id is None or q.sheet_id not in gone]

    def _ask_about_cuts(self, s: Stencil) -> None:
        usable = s.usable
        if len(usable) > 1:
            s.questions = [q for q in s.questions if q.name != "unclear"]
            self._raise(s, "first-cut", usable[-1].at, usable[0], f"first cut on {usable[0].sheet_id}")
        for c in usable:
            foils = {c.foil_um, c.session.foil_um if c.session else None} - {None}
            if s.line is not None and foils - {s.line.foil_um}:
                found = " and ".join(str(f) for f in sorted(foils))
                self._raise(s, "foil", c.at, c, f"{found} µm on {c.sheet_id}, ordered {s.line.foil_um}")
            problem = c.session.problem if c.session else None
            if problem is not None and c.ended and not (c.session.end and c.session.end.payload.get("problem_solved")):
                self._raise(s, "sheet-problem", problem.created_at, c, f"{c.sheet_id}: {problem.payload.get('reason')}")
        if usable and usable[-1].source.payload.get("code", "").startswith("W"):
            c = usable[-1]
            self._raise(s, "warning", c.at, c, f"{c.source.payload['code']}: {c.source.payload.get('message', '')}")
        change = next(
            (e for e in reversed(self.events)
             if e.traveller_id == s.traveller_id and e.event_status == "laser.restart"
             and e.payload.get("reason") == "Customer change"),
            None,
        )
        recut = [c for c in usable if change is not None and c.at > change.created_at]
        if recut:
            if change.payload.get("previous") == "kept":
                self._raise(s, "bill", recut[-1].at, recut[-1])
            self._raise(s, "revision", recut[-1].at, recut[-1])
        if not s.cuts and not s.earlier and not s.questions and s.line is not None:
            ran = [r for r in self.runs if r.sheet_id == s.line.sheet_id]
            if ran and all(r.ended_at and r.whole and not r.aborted for r in ran):
                self._raise(s, "unclear", ran[-1].ended_at, None, f"{s.line.sheet_id} ran without cutting it")


def _label(e: Event) -> str:
    return {
        "laser.scrap": "scrapped",
        "laser.restart": "restart",
        "laser.problem": "problem at the laser",
        "packing.problem": "packing problem",
        "packing.pack": "packed",
    }[e.event_status]
