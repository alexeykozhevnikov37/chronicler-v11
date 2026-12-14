"""Report of a domain agent: parsing and validation (spec 8.3)."""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from jsonschema import Draft202012Validator

from .calendar import Calendar, Period, WorldDate, parse_date
from .config import Limits
from .roles import DOMAIN_ROLES

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}


def _obj(**props: dict) -> dict:
    return {"type": "object", "properties": props, "required": list(props),
            "additionalProperties": False}


def _arr(item: dict) -> dict:
    return {"type": "array", "items": item}


REPORT_SCHEMA: dict = _obj(
    headline=_STR,
    report=_STR,
    entities=_STRS,
    inbox_done=_arr(_obj(id=_STR, result={"type": "string", "enum": ["done", "rejected"]}, note=_STR)),
    inbox_out=_arr(_obj(to={"type": "string", "enum": list(DOMAIN_ROLES)},
                        kind={"type": "string", "const": "effect"}, about=_STRS, when=_STR,
                        text=_STR)),
    schedule=_arr(_obj(date=_STR, about=_STRS, what=_STR)),
    shared_proposals=_arr(_obj(target={"type": "string", "enum": ["canon", "technology"]},
                               text=_STR, reason=_STR)),
    inquiries=_arr(_obj(question=_STR, boundary=_STR)),
    log=_STR,
)

_VALIDATOR = Draft202012Validator(REPORT_SCHEMA)


class ReportError(ValueError):
    pass


def parse_report(text: str) -> dict:
    try:
        data = json.loads(text.strip())
    except json.JSONDecodeError as e:
        raise ReportError(f"invalid JSON: {e}") from e
    if not isinstance(data, dict):
        raise ReportError("the report must be a JSON object")
    return data


@dataclass
class Report:
    headline: str = ""
    report: str = ""
    entities: list[str] = field(default_factory=list)
    inbox_done: list[dict] = field(default_factory=list)
    inbox_out: list[dict] = field(default_factory=list)
    schedule: list[dict] = field(default_factory=list)
    shared_proposals: list[dict] = field(default_factory=list)
    inquiries: list[dict] = field(default_factory=list)
    log: str = ""


def _path(parts) -> str:
    out = ""
    for p in parts:
        out += f"[{p}]" if isinstance(p, int) else (f".{p}" if out else str(p))
    return out or "(root)"


def schema_errors(data) -> list[str]:
    found = sorted(_VALIDATOR.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    return [f"{_path(e.absolute_path)}: {e.message}" for e in found]


def _text(v) -> bool:
    return bool(v.strip())


def validate_report(data: dict, *, mode: str, period: Period | None,
                    cal: Calendar, ran_before: list[str],
                    pending_ids: set[str], limits: Limits,
                    known_ids: set[str] | None = None) -> tuple[Report | None, list[str]]:
    errors = schema_errors(data)
    if errors:
        return None, errors

    def date_of(it: dict, name: str, path: str) -> WorldDate | None:
        try:
            d = parse_date(it[name])
        except ValueError:
            errors.append(f"{path}.{name}: not a Y-MM-DD date: {it[name]!r}")
            return None
        if not cal.valid(d):
            errors.append(f"{path}.{name}: {d} is not a date of this calendar")
            return None
        return d

    def need_text(it: dict, name: str, path: str) -> None:
        if not _text(it[name]):
            errors.append(f"{path}.{name}: must be a non-empty string")

    headline = data["headline"]
    if "\n" in headline or "\r" in headline:
        errors.append("headline: must be one line")
    elif len(headline) > limits.headline_chars:
        errors.append(f"headline: {len(headline)} characters, at most {limits.headline_chars} are allowed")
    elif mode == "tick" and not _text(headline):
        errors.append("headline: must be a non-empty string in a tick call")
    words = len(data["report"].split())
    if not words:
        errors.append("report: must be a non-empty string")
    elif words > limits.report_words:
        errors.append(f"report: {words} words, at most {limits.report_words} are allowed")
    seen_entities: set[str] = set()
    for i, eid in enumerate(data["entities"]):
        if eid in seen_entities:
            errors.append(f"entities[{i}]: {eid!r} is listed twice")
        seen_entities.add(eid)
        if known_ids is not None and eid not in known_ids:
            errors.append(f"entities[{i}]: {eid!r} is not an entity of this world")

    for i, it in enumerate(data["inbox_done"]):
        p = f"inbox_done[{i}]"
        if it["id"] not in pending_ids:
            errors.append(f"{p}.id: {it['id']!r} is not a pending request")
        if it["result"] == "rejected" and not _text(it["note"]):
            errors.append(f"{p}.note: a rejection needs a non-empty note")

    for i, it in enumerate(data["inbox_out"]):
        p = f"inbox_out[{i}]"
        if it["to"] not in ran_before:
            errors.append(f"{p}.to: {it['to']!r} must be a role that already ran in this tick "
                          f"({', '.join(ran_before)})")
        date_of(it, "when", p)
        need_text(it, "text", p)

    for i, it in enumerate(data["schedule"]):
        p = f"schedule[{i}]"
        d = date_of(it, "date", p)
        if d is not None and period is not None and d <= period.end:
            errors.append(f"{p}.date: {d} must be later than the period end {period.end}")
        need_text(it, "what", p)

    for i, it in enumerate(data["shared_proposals"]):
        need_text(it, "text", f"shared_proposals[{i}]")
        need_text(it, "reason", f"shared_proposals[{i}]")

    for i, it in enumerate(data["inquiries"]):
        need_text(it, "question", f"inquiries[{i}]")

    if errors:
        return None, errors
    return Report(headline=headline, report=data["report"], entities=data["entities"],
                  inbox_done=data["inbox_done"], inbox_out=data["inbox_out"],
                  schedule=data["schedule"], shared_proposals=data["shared_proposals"],
                  inquiries=data["inquiries"], log=data["log"]), []
