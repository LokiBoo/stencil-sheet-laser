"""Station definitions, loaded from stations.yaml next to this file.

The file is read on every call, so an edit takes effect without a restart.
Set STATIONS_FILE to use another one.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import yaml

from .stock import LOCATIONS, REASONS, SHEET_TYPES

# The position of a sheet or traveller that has no steps at a station yet.
START = "start"
SCOPES = ("sheet", "traveller", "any")
DEFAULT_IDLE_LOGOUT_SECONDS = 120


def stations_file() -> Path:
    return Path(os.environ.get("STATIONS_FILE") or Path(__file__).with_name("stations.yaml"))


def _parse_stock(raw: object, where: str) -> dict | None:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError(f'{where}: "stock" must be a mapping.')
    item, quantity = raw.get("item"), raw.get("quantity")
    if item not in ("ask", "held") and item not in SHEET_TYPES:
        raise ValueError(f'{where}: stock "item" must be ask, held or a sheet type.')
    if quantity != "all" and (isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0):
        raise ValueError(f'{where}: stock "quantity" must be all or a number above 0.')
    for key in ("from", "to"):
        if raw.get(key) not in LOCATIONS:
            raise ValueError(f'{where}: stock "{key}" must be a known location.')
    if raw.get("reason") not in REASONS or raw["reason"] == "reversal":
        raise ValueError(f'{where}: stock "reason" is not one an action may give.')
    return {"item": item, "quantity": quantity, "from": raw["from"], "to": raw["to"], "reason": raw["reason"]}


def _parse_action(raw: object, where: str) -> dict:
    if not isinstance(raw, dict) or not isinstance(raw.get("event_status"), str):
        raise ValueError(f'{where}: an action needs an "event_status".')
    scope = raw.get("scope", "any")
    if scope not in SCOPES:
        raise ValueError(f'{where}: "scope" must be one of {", ".join(SCOPES)}.')
    after = raw.get("after")
    if after is not None and (not isinstance(after, list) or not after):
        raise ValueError(f'{where}: "after" must be a non-empty list.')
    return {
        "event_status": raw["event_status"],
        "label": raw.get("label") or raw["event_status"],
        "scope": scope,
        "after": after,
        "reasons": list(raw.get("reasons") or []),
        "stock": _parse_stock(raw.get("stock"), where),
    }


def _parse(doc: object, file: Path) -> list[dict]:
    entries = doc.get("stations") if isinstance(doc, dict) else None
    if not isinstance(entries, list) or not entries:
        raise ValueError(f'{file}: expected a non-empty "stations:" list.')
    stations = []
    for i, entry in enumerate(entries):
        where = f"{file}: stations[{i}]"
        actions = [_parse_action(a, f"{where} actions[{j}]") for j, a in enumerate(entry.get("actions") or [])]
        if not actions:
            raise ValueError(f"{where}: at least one action is required.")
        known = {START} | {a["event_status"] for a in actions if a["after"] is not None}
        for a in actions:
            for prior in a["after"] or []:
                if prior not in known:
                    raise ValueError(f'{where}: {a["event_status"]} is "after" {prior}, which is not a step here.')
        stations.append(
            {
                "slug": entry["slug"],
                "name": entry.get("name") or entry["slug"],
                "require_operator": entry.get("require_operator") is not False,
                "idle_logout_seconds": entry.get("idle_logout_seconds", DEFAULT_IDLE_LOGOUT_SECONDS),
                "scan_every_stencil": bool(entry.get("scan_every_stencil", False)),
                "actions": actions,
            }
        )
    return stations


def load_stations(path: Path | None = None) -> list[dict]:
    file = path or stations_file()
    return _parse(yaml.safe_load(file.read_text(encoding="utf-8")), file)


def load_station(slug: str, path: Path | None = None) -> dict | None:
    return next((s for s in load_stations(path) if s["slug"] == slug), None)


def action(station: dict, event_status: str) -> dict | None:
    return next((a for a in station["actions"] if a["event_status"] == event_status), None)


def steps(station: dict) -> list[dict]:
    """Actions that take part in the sequence. The rest are allowed any time."""
    return [a for a in station["actions"] if a["after"] is not None]


def allowed_actions(station: dict, position: str, scope: str) -> list[str]:
    """What a sheet or traveller at `position` may record next, in file order."""
    return [
        a["event_status"]
        for a in station["actions"]
        if a["scope"] in (scope, "any") and (a["after"] is None or position in a["after"])
    ]


def mermaid(station: dict) -> str:
    """The station's sequence as a Mermaid state diagram."""

    def node(status: str) -> str:
        return "[*]" if status == START else status.replace(".", "_").replace("-", "_")

    lines = ["stateDiagram-v2"]
    for a in steps(station):
        lines.append(f'    state "{a["label"]} ({a["scope"]})" as {node(a["event_status"])}')
        for prior in a["after"]:
            lines.append(f"    {node(prior)} --> {node(a['event_status'])}")
    return "\n".join(lines)


if __name__ == "__main__":
    wanted = sys.argv[1:]
    for station in load_stations():
        if not wanted or station["slug"] in wanted:
            print(f"%% {station['slug']}\n{mermaid(station)}\n")
