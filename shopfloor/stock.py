"""The sheet stock ledger: movements in, balances out.

Every movement takes a number of sheets of one type from one location to
another, for a reason, and names the sheet and the event that caused it. Rows
are never changed. A mistake is undone with a reversal, an equal and opposite
movement that names the one it reverses. A balance is everything that moved
into a location minus everything that moved out.

Physical locations are places a sheet can be. Virtual locations are where
sheets come from or go to outside the shop, so every movement has a real from
and to.

The ledger is a JSON Lines file, oldest first.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# The item master: straight sheets by foil thickness in microns.
SHEET_TYPES = (
    "sheet-80",
    "sheet-100",
    "sheet-120",
    "sheet-130",
    "sheet-150",
    "sheet-180",
    "sheet-200",
    "sheet-250",
)
LOCATIONS = {
    "stores": "physical",
    "warehouse": "physical",
    "wip": "physical",
    "scrap": "physical",
    "supplier": "virtual",
    "consumed": "virtual",
    "adjustment": "virtual",
}
REASONS = ("receipt", "issue", "consume", "scrap", "transfer", "adjust", "reversal")


class StockError(Exception):
    """A movement the ledger cannot take. status is the HTTP-style answer."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Movement:
    """Sheets moved from one location to another."""

    id: int
    created_at: datetime
    item: str
    from_location: str
    to_location: str
    quantity: int
    reason: str
    sheet_id: str | None = None
    traveller_id: str | None = None
    source_event_id: int | None = None
    reverses_id: int | None = None
    operator_id: str | None = None
    note: str | None = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "created_at": self.created_at.isoformat(),
            "item": self.item,
            "from": self.from_location,
            "to": self.to_location,
            "quantity": self.quantity,
            "reason": self.reason,
            "sheet_id": self.sheet_id,
            "traveller_id": self.traveller_id,
            "source_event_id": self.source_event_id,
            "reverses_id": self.reverses_id,
            "operator_id": self.operator_id,
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, row: dict) -> Movement:
        return cls(
            id=row["id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            item=row["item"],
            from_location=row["from"],
            to_location=row["to"],
            quantity=row["quantity"],
            reason=row["reason"],
            sheet_id=row.get("sheet_id"),
            traveller_id=row.get("traveller_id"),
            source_event_id=row.get("source_event_id"),
            reverses_id=row.get("reverses_id"),
            operator_id=row.get("operator_id"),
            note=row.get("note"),
        )


class Ledger:
    """Stock movements kept in a JSON Lines file. Rows are only ever appended."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        self._rows: list[Movement] = []
        if self.path.exists():
            with self.path.open(encoding="utf-8") as fh:
                self._rows = [Movement.from_dict(json.loads(line)) for line in fh if line.strip()]

    def __iter__(self) -> Iterator[Movement]:
        return iter(list(self._rows))

    def __len__(self) -> int:
        return len(self._rows)

    def get(self, movement_id: int) -> Movement | None:
        return next((m for m in self._rows if m.id == movement_id), None)

    def move(
        self,
        *,
        created_at: datetime,
        item: str,
        from_location: str,
        to_location: str,
        quantity: int,
        reason: str,
        sheet_id: str | None = None,
        traveller_id: str | None = None,
        source_event_id: int | None = None,
        reverses_id: int | None = None,
        operator_id: str | None = None,
        note: str | None = None,
    ) -> Movement:
        """Record one movement and return it with its id."""
        if item not in SHEET_TYPES:
            raise StockError(422, f'Unknown item "{item}".')
        for location in (from_location, to_location):
            if location not in LOCATIONS:
                raise StockError(422, f'Unknown location "{location}".')
        if from_location == to_location:
            raise StockError(422, '"from" and "to" must differ.')
        if reason not in REASONS:
            raise StockError(422, f'Unknown reason "{reason}".')
        if quantity <= 0:
            raise StockError(422, "quantity must be above 0.")
        row = Movement(
            id=self._rows[-1].id + 1 if self._rows else 1,
            created_at=created_at,
            item=item,
            from_location=from_location,
            to_location=to_location,
            quantity=quantity,
            reason=reason,
            sheet_id=sheet_id,
            traveller_id=traveller_id,
            source_event_id=source_event_id,
            reverses_id=reverses_id,
            operator_id=operator_id,
            note=note,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row.to_dict(), ensure_ascii=False) + "\n")
        self._rows.append(row)
        return row

    def reverse(
        self,
        original: Movement,
        *,
        created_at: datetime,
        operator_id: str | None = None,
        note: str | None = None,
        source_event_id: int | None = None,
    ) -> Movement:
        """Undo a movement with an equal and opposite one."""
        if original.reason == "reversal":
            raise StockError(409, "A reversal cannot itself be reversed; record a new movement.")
        already = next((m.id for m in self._rows if m.reverses_id == original.id), None)
        if already is not None:
            raise StockError(409, f"Movement {original.id} is already reversed by {already}.")
        return self.move(
            created_at=created_at,
            item=original.item,
            from_location=original.to_location,
            to_location=original.from_location,
            quantity=original.quantity,
            reason="reversal",
            sheet_id=original.sheet_id,
            traveller_id=original.traveller_id,
            source_event_id=source_event_id,
            reverses_id=original.id,
            operator_id=operator_id,
            note=note,
        )

    def caused_by(self, event_id: int) -> list[Movement]:
        """The movements an event made."""
        return [m for m in self._rows if m.source_event_id == event_id and m.reason != "reversal"]

    def held(self, location: str, sheet_id: str) -> dict[str, int]:
        """What one sheet id has at a location, per sheet type: in minus out."""
        totals: dict[str, int] = defaultdict(int)
        for m in self._rows:
            if m.sheet_id != sheet_id:
                continue
            if m.to_location == location:
                totals[m.item] += m.quantity
            if m.from_location == location:
                totals[m.item] -= m.quantity
        return {item: qty for item, qty in sorted(totals.items()) if qty > 0}

    def balances(self, include_virtual: bool = False) -> dict[tuple[str, str], int]:
        """On-hand balances per (item, location). Virtual locations only when asked."""
        totals: dict[tuple[str, str], int] = defaultdict(int)
        for m in self._rows:
            totals[(m.item, m.to_location)] += m.quantity
            totals[(m.item, m.from_location)] -= m.quantity
        return {
            key: qty
            for key, qty in sorted(totals.items())
            if qty != 0 and (include_virtual or LOCATIONS[key[1]] == "physical")
        }
