"""Technology files (§7.4): parsing, validation, absorbed-id resolution."""
from __future__ import annotations

from dataclasses import dataclass, field

from .calendar import parse_date
from .config import Limits
from .textio import load_yaml

STATUSES = ("common", "limited", "secret", "lost")


@dataclass
class TechEntry:
    id: str
    name: str
    status: str
    known_by: list[str] = field(default_factory=list)
    since: str = ""
    requires: list[str] = field(default_factory=list)
    notes: str = ""
    absorbs: list[str] = field(default_factory=list)


def parse_tech(text: str) -> list[TechEntry]:
    data = load_yaml(text)
    if data is None:
        return []
    if not isinstance(data, list):
        raise ValueError("technology file must be a YAML list")
    out = []
    for i, e in enumerate(data):
        if not isinstance(e, dict):
            raise ValueError(f"technology entry {i} is not a mapping")
        if not e.get("id"):
            raise ValueError(f"technology entry {i} has no id")
        for key in ("known_by", "requires", "absorbs"):
            v = e.get(key)
            if v is not None and not isinstance(v, list):
                raise ValueError(f"technology entry '{e['id']}': {key} must be a list")
        out.append(TechEntry(
            id=str(e["id"]), name=str(e.get("name", "")), status=str(e.get("status", "")),
            known_by=list(e.get("known_by") or []), since=str(e.get("since", "")),
            requires=list(e.get("requires") or []), notes=str(e.get("notes") or ""),
            absorbs=list(e.get("absorbs") or [])))
    return out


def validate_tech(entries: list[TechEntry], limits: Limits) -> list[str]:
    msgs = []
    if len(entries) > limits.tech_entries:
        msgs.append(f"{len(entries)} technology entries, cap is {limits.tech_entries}")
    seen: set[str] = set()
    for e in entries:
        if e.id in seen:
            msgs.append(f"duplicate technology id '{e.id}'")
        seen.add(e.id)
        if e.status not in STATUSES:
            msgs.append(f"technology '{e.id}': status '{e.status}' not one of {', '.join(STATUSES)}")
        try:
            parse_date(e.since)
        except ValueError:
            msgs.append(f"technology '{e.id}': since '{e.since}' is not a Y-MM-DD date")
    return msgs


def resolve(all_entries: list[TechEntry], id: str) -> TechEntry | None:
    for e in all_entries:
        if e.id == id:
            return e
    for e in all_entries:
        if id in e.absorbs:
            return e
    return None
