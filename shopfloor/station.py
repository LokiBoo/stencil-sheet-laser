"""A station: who is logged in, and the actions they record.

``Station.record()`` is what pressing a button does. It checks that the action
may come next for that sheet or traveller, then writes the event and the sheet
stock the action moves. ``Station.void()`` cancels an event with a new one and
reverses the stock it moved.

Times are passed in, so a shift can be replayed from a log.
"""

from __future__ import annotations

from datetime import datetime

from .events import VOID, Event, EventLog, in_order, live
from .sheets import is_complete, sheet_type, sheets_of
from .stations import START, action, allowed_actions, load_station, steps
from .stock import SHEET_TYPES, Ledger

# Badges scan as "op" and the operator id, e.g. "opJana". Anything else
# scanned at the login prompt is refused.
BADGE_PREFIX = "op"
LOGIN = "station.login"
LOGOUT = "station.logout"
LOGIN_REFUSED = "station.login-refused"
# What a restart says about the stencil cut before it.
RESTART_PREVIOUS = ("scrap", "kept")


class StationError(Exception):
    """An action the station refuses. status is the HTTP-style answer."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


class Station:
    """One station's screen, writing to the shared event log and ledger."""

    def __init__(self, slug: str, events: EventLog, ledger: Ledger, config: dict | None = None):
        self.slug = slug
        self.events = events
        self.ledger = ledger
        self._config = config

    @property
    def config(self) -> dict:
        """The station's definition, read from stations.yaml unless one was given."""
        if self._config is not None:
            return self._config
        station = load_station(self.slug)
        if station is None:
            raise StationError(404, f'No station "{self.slug}" in stations.yaml.')
        return station

    # Logging in and out.

    def operator(self) -> str | None:
        """Who is logged in here now."""
        for e in reversed(in_order(self.events)):
            if e.station_id != self.slug:
                continue
            if e.event_status == LOGIN:
                return e.operator_id
            if e.event_status == LOGOUT:
                return None
        return None

    def login(self, badge: str, *, at: datetime) -> Event:
        """Log in with a badge scan. Another operator's badge takes the station over."""
        operator_id = badge[len(BADGE_PREFIX):] if badge.startswith(BADGE_PREFIX) else ""
        if not operator_id:
            self.events.append(
                created_at=at, station_id=self.slug, event_status=LOGIN_REFUSED, payload={"scanned": badge}
            )
            raise StationError(401, "That is not a badge. Scan your badge to log in.")
        current = self.operator()
        if current == operator_id:
            raise StationError(409, f"{operator_id} is already logged in.")
        if current is not None:
            self.logout(at=at, reason="takeover")
        return self.events.append(created_at=at, station_id=self.slug, event_status=LOGIN, operator_id=operator_id)

    def logout(self, *, at: datetime, reason: str = "badge") -> Event:
        """Log out: by badge, by the idle timeout ("idle"), or when someone takes over."""
        current = self.operator()
        if current is None:
            raise StationError(409, "Nobody is logged in.")
        return self.events.append(
            created_at=at, station_id=self.slug, event_status=LOGOUT, operator_id=current, payload={"reason": reason}
        )

    # Where a sheet or traveller is in the sequence.

    def latest_step(self, *, traveller_id: str | None = None, sheet_id: str | None = None) -> Event | None:
        """The latest live step here for a traveller, or for a sheet if no traveller is given."""
        statuses = {a["event_status"] for a in steps(self.config)}
        candidates = [
            e
            for e in in_order(live(self.events))
            if e.station_id == self.slug and e.event_status in statuses and _is_subject(e, traveller_id, sheet_id)
        ]
        return candidates[-1] if candidates else None

    def position(self, *, traveller_id: str | None = None, sheet_id: str | None = None) -> str:
        latest = self.latest_step(traveller_id=traveller_id, sheet_id=sheet_id)
        return latest.event_status if latest else START

    def allowed(self, *, traveller_id: str | None = None, sheet_id: str | None = None) -> list[str]:
        scope = "traveller" if traveller_id is not None else "sheet"
        return allowed_actions(self.config, self.position(traveller_id=traveller_id, sheet_id=sheet_id), scope)

    # Recording.

    def record(
        self,
        event_status: str,
        *,
        at: datetime,
        traveller_id: str | None = None,
        sheet_id: str | None = None,
        payload: dict | None = None,
    ) -> Event:
        """Record one action with its stock movement. Raises StationError if it is refused."""
        with self.events.locked():
            return self._record(event_status, at=at, traveller_id=traveller_id, sheet_id=sheet_id, payload=payload)

    def _record(
        self, event_status: str, *, at: datetime, traveller_id: str | None, sheet_id: str | None, payload: dict | None
    ) -> Event:
        station = self.config
        act = action(station, event_status)
        if act is None:
            raise StationError(422, f'"{event_status}" is not an action at {station["name"]}.')
        payload = dict(payload or {})
        _check_scope(act, traveller_id, sheet_id)
        operator_id = self.operator()
        if station["require_operator"] and operator_id is None:
            raise StationError(401, "Log in before recording anything.")
        if act["after"] is not None:
            at_step = self.position(traveller_id=traveller_id, sheet_id=sheet_id)
            if event_status not in self.allowed(traveller_id=traveller_id, sheet_id=sheet_id):
                raise StationError(409, f"{act['label']} cannot follow {at_step} for {traveller_id or sheet_id}.")
        self._check_rules(event_status, traveller_id, sheet_id, payload)

        moves = []
        if act["stock"] is not None:
            moves = self._resolve_stock(act["stock"], sheet_id, payload)
            if len(moves) == 1:
                payload.update(item=moves[0][0], quantity=moves[0][1])
            else:
                payload["items"] = dict(moves)
        event = self.events.append(
            created_at=at,
            station_id=self.slug,
            event_status=event_status,
            traveller_id=traveller_id,
            sheet_id=sheet_id,
            operator_id=operator_id,
            payload=payload,
        )
        for item, quantity in moves:
            effect = act["stock"]
            self.ledger.move(
                created_at=at,
                item=item,
                from_location=effect["from"],
                to_location=effect["to"],
                quantity=quantity,
                reason=effect["reason"],
                sheet_id=sheet_id,
                traveller_id=traveller_id,
                source_event_id=event.id,
                operator_id=operator_id,
            )
        return event

    def open_problem(self, sheet_id: str) -> Event | None:
        """The problem reported on the sheet since Start. If there is one, Complete asks whether it was solved."""
        problem = None
        for e in in_order(live(self.events)):
            if e.sheet_id == sheet_id and e.event_status == "laser.start":
                problem = None
            elif e.sheet_id == sheet_id and e.event_status == "laser.problem" and e.traveller_id is None:
                problem = e
        return problem

    def _check_rules(self, event_status: str, traveller_id: str | None, sheet_id: str | None, payload: dict) -> None:
        """The laser's rules beyond the step sequence."""
        if event_status == "laser.scan":
            if self.position(sheet_id=sheet_id) == START:
                raise StationError(409, f"Start {sheet_id} before scanning its stencils.")
            if is_complete(self.events, sheet_id):
                raise StationError(409, f"{sheet_id} is already complete.")
            self._check_sheet_type(traveller_id, sheet_id)
        elif event_status == "laser.stencils-scanned":
            payload["scanned"] = self._scans_since_start(sheet_id)
        elif event_status == "laser.complete":
            if payload.get("problem_solved") not in (None, True, False):
                raise StationError(422, "Answer yes or no: problem solved? (payload.problem_solved)")
            if self.config["scan_every_stencil"] and self.position(sheet_id=sheet_id) != "laser.stencils-scanned":
                raise StationError(409, f"Scan every stencil on {sheet_id}, then press Done.")
        elif event_status == "laser.scrap":
            if sheet_id is None:
                raise StationError(422, "Scan the sheet the bad stencil was cut on.")
        elif event_status == "laser.restart":
            if payload.get("previous") not in RESTART_PREVIOUS:
                raise StationError(422, "Say whether the first stencil is scrap or kept (payload.previous).")
            if not self.config["scan_every_stencil"]:
                return  # Which sheets a stencil is on is known here only from scans.
            cut_on = sheets_of(self.events, traveller_id)
            if not cut_on or not is_complete(self.events, cut_on[-1]):
                raise StationError(409, f"{traveller_id} can be restarted once its sheet is complete.")

    def _check_sheet_type(self, traveller_id: str, sheet_id: str) -> None:
        """A traveller's stencils are cut from one sheet type."""
        new = sheet_type(self.events, sheet_id)
        earlier = {sheet_type(self.events, s) for s in sheets_of(self.events, traveller_id)} - {None}
        if earlier and new not in earlier:
            raise StationError(
                422,
                f"{traveller_id} is cut from {', '.join(sorted(earlier))} and {sheet_id} is {new}. "
                "Pick the sheet type for this stencil.",
            )

    def _scans_since_start(self, sheet_id: str) -> int:
        count = 0
        for e in in_order(live(self.events)):
            if e.sheet_id != sheet_id:
                continue
            if e.event_status == "laser.start":
                count = 0
            elif e.event_status == "laser.scan":
                count += 1
        return count

    def _resolve_stock(self, effect: dict, sheet_id: str, payload: dict) -> list[tuple[str, int]]:
        """The (sheet type, quantity) pairs an action's stock block moves this time."""
        if effect["item"] == "ask":
            item = payload.get("item")
            if item not in SHEET_TYPES:
                raise StationError(422, "Pick the sheet type (payload.item).")
            held = {item: effect["quantity"]} if effect["quantity"] != "all" else {}
        elif effect["item"] == "held":
            held = self.ledger.held(effect["from"], sheet_id)
            if effect["quantity"] != "all":
                held = {item: min(qty, effect["quantity"]) for item, qty in held.items()}
        else:
            held = {effect["item"]: effect["quantity"]}
        return [(item, qty) for item, qty in held.items() if qty > 0]

    # Voiding.

    def void(self, event_id: int, *, at: datetime, reason: str) -> Event:
        """Cancel an event with an event.void row, and reverse the stock it moved.

        A step can only be voided while it is the latest step of its traveller,
        or of its sheet, so the sequence unwinds from the end.
        """
        if not reason.strip():
            raise StationError(422, "A void needs a reason.")
        with self.events.locked():
            return self._void(event_id, at=at, reason=reason)

    def _void(self, event_id: int, *, at: datetime, reason: str) -> Event:
        operator_id = self.operator()
        if self.config["require_operator"] and operator_id is None:
            raise StationError(401, "Log in before recording anything.")
        target = self.events.get(event_id)
        if target is None:
            raise StationError(404, f"No event {event_id}.")
        if target.station_id != self.slug:
            raise StationError(409, f"Event {event_id} was recorded at {target.station_id}; void it there.")
        if target.event_status == VOID:
            raise StationError(409, "A void cannot itself be voided.")
        already = next((e.id for e in self.events if e.voids_id == target.id), None)
        if already is not None:
            raise StationError(409, f"Event {target.id} is already voided by event {already}.")
        if any(a["event_status"] == target.event_status for a in steps(self.config)):
            latest = self.latest_step(traveller_id=target.traveller_id, sheet_id=target.sheet_id)
            if latest is None or latest.id != target.id:
                raise StationError(
                    409, f"Only the latest step can be voided (that is event {latest.id if latest else 'none'})."
                )
        void = self.events.append(
            created_at=at,
            station_id=self.slug,
            event_status=VOID,
            traveller_id=target.traveller_id,
            sheet_id=target.sheet_id,
            operator_id=operator_id,
            payload={"reason": reason.strip()},
            voids_id=target.id,
        )
        for movement in self.ledger.caused_by(target.id):
            self.ledger.reverse(
                movement,
                created_at=at,
                operator_id=operator_id,
                note=f"Void of event {target.id}: {reason.strip()}",
                source_event_id=void.id,
            )
        return void


def _is_subject(e: Event, traveller_id: str | None, sheet_id: str | None) -> bool:
    if traveller_id is not None:
        return e.traveller_id == traveller_id
    return e.sheet_id == sheet_id and e.traveller_id is None


def _check_scope(act: dict, traveller_id: str | None, sheet_id: str | None) -> None:
    scope, label = act["scope"], act["label"]
    if scope == "sheet" and (sheet_id is None or traveller_id is not None):
        raise StationError(422, f"{label} is recorded against a sheet. Scan the sheet, not a traveller.")
    if scope == "traveller" and traveller_id is None:
        raise StationError(422, f"{label} is recorded against a traveller. Scan the traveller first.")
    if scope == "any" and traveller_id is None and sheet_id is None:
        raise StationError(422, f"{label} needs a sheet or a traveller.")
    if act["event_status"] == "laser.scan" and sheet_id is None:
        raise StationError(422, "Scan the sheet before its stencils.")
