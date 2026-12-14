"""The world sheet of Genesis (§8.8): its schema, its checks and `world.yaml` from it (§5.7)."""
from __future__ import annotations

from .calendar import Calendar, parse_date
from .config import Limits
from .notes import Note, render_notes
from .schemas import _STR, _STRS, _arr, _obj

MAGIC_LEVELS = ("none", "low", "medium", "high")

SHEET_SCHEMA: dict = _obj(
    known_world={"type": "boolean"},
    magic={"type": "string", "enum": list(MAGIC_LEVELS)},
    magic_notes=_STR,
    prolog=_STR,
    world_notes=_STRS,
    imagined=_STRS,
    calendar=_obj(
        months=_arr(_obj(name=_STR, days={"type": "integer"})),
        seasons=_arr(_obj(name=_STR, months=_STRS)),
        start_date=_STR,
    ),
)


def _calendar_errors(calendar, label: str) -> tuple[Calendar | None, list[str]]:
    errors: list[str] = []
    try:
        months = calendar["months"]
        if not months:
            return None, [f"{label}: the calendar needs at least one month"]
        names = [m["name"] for m in months]
        for m in months:
            if not isinstance(m["days"], int) or isinstance(m["days"], bool) or m["days"] < 1:
                errors.append(f"{label}: month {m['name']!r} needs a positive whole number of days")
        if len(set(names)) != len(names):
            errors.append(f"{label}: month names must be unique")
        hard = len(errors)
        for s in calendar.get("seasons") or []:
            for month in s["months"]:
                if month not in names:
                    errors.append(f"{label}: season {s['name']!r} names the month {month!r}, "
                                  "which is not in the calendar")
        if hard:
            return None, errors
        if errors:    # a season is wrong; the months still serve the date checks
            return Calendar([(m["name"], m["days"]) for m in months], []), errors
        return Calendar.from_world({"calendar": calendar}), []
    except (KeyError, TypeError, ValueError, AttributeError) as e:
        return None, [f"{label}: the calendar is malformed ({type(e).__name__}: {e})"]


def check_sheet(sheet: dict, limits: Limits) -> list[str]:
    """What is wrong with a sheet that fits `SHEET_SCHEMA`."""
    cal, errors = _calendar_errors(sheet.get("calendar"), "calendar")
    if cal is not None:
        start = sheet["calendar"].get("start_date")
        try:
            day = parse_date(start)
        except ValueError:
            errors.append(f"calendar.start_date: {start!r} is not a Y-MM-DD date")
        else:
            if day.year < 0:
                errors.append(f"calendar.start_date: {start!r} is before year 1")
            elif not cal.valid(day):
                errors.append(f"calendar.start_date: {start!r} is not a date of this calendar")
    notes = sheet.get("world_notes") or []
    if len(notes) > limits.notes_max:
        errors.append(f"world_notes: {len(notes)} notes, cap is {limits.notes_max}")
    for i, text in enumerate(notes):
        if len(text) > limits.note_chars:
            errors.append(f"world_notes[{i}]: {len(text)} characters, cap is {limits.note_chars}")
        if not text.strip() or len(text.splitlines()) > 1:
            errors.append(f"world_notes[{i}]: must be one non-empty line")
    imagined = sheet.get("imagined") or []
    if imagined and sheet.get("known_world"):
        errors.append("imagined: must be empty for a known world")
    if len(imagined) > limits.imagined_items:
        errors.append(f"imagined: {len(imagined)} items, cap is {limits.imagined_items}")
    for i, text in enumerate(imagined):
        if not text.strip() or len(text.splitlines()) > 1:
            errors.append(f"imagined[{i}]: must be one non-empty line")
    if not str(sheet.get("prolog") or "").strip():
        errors.append("prolog: must not be empty")
    return errors


def world_yaml(sheet: dict, name: str) -> dict:
    """The content of `world.yaml`."""
    calendar = sheet["calendar"]
    return {"name": name, "known_world": sheet["known_world"], "magic": sheet["magic"],
            "magic_notes": sheet["magic_notes"], "start_date": calendar["start_date"],
            "calendar": {k: v for k, v in calendar.items() if k != "start_date"}}


def notes_lines(world_notes: list[str]) -> str:
    return render_notes([Note(f"n-{i:02d}", text, "P-0001") for i, text in enumerate(world_notes, 1)])
