"""The order list: the stencils released to the floor.

Exported from the planning system as CSV, one row per stencil, with the due
date and the sheet the stencil was nested on.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path


@dataclass(frozen=True)
class OrderLine:
    """One stencil of an order, as released."""

    traveller_id: str
    order_id: str
    customer: str
    foil_um: int
    due: date
    released_at: datetime
    sheet_id: str


def order_id(traveller_id: str) -> str:
    """The job part of a traveller key: 2600431-01 belongs to order 2600431."""
    return traveller_id.split("-", 1)[0]


def load_order_lines(path: Path | str) -> dict[str, OrderLine]:
    """The order list keyed by traveller."""
    lines: dict[str, OrderLine] = {}
    with Path(path).open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            lines[row["traveller"]] = OrderLine(
                traveller_id=row["traveller"],
                order_id=row["order"],
                customer=row["customer"],
                foil_um=int(row["foil_um"]),
                due=date.fromisoformat(row["due"]),
                released_at=datetime.fromisoformat(row["released"]),
                sheet_id=row["sheet"],
            )
    return lines
