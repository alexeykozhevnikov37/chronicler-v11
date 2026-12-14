"""Observe and Intervene: the intake of an Intervention, the choice of a span and the notes (§8.1, §8.2)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from src import step

from . import chron, chronicle, current, knowledge
from .blocks import Choice, ChoiceBlock
from .calendar import Calendar, Span, WorldDate, parse_date, within_limits
from .config import Limits
from .engine import App
from .inputs import NOTES, WORLD
from .notes import apply_notes, check_wishes, parse_notes
from .schemas import _STR, _arr, _obj
from .state import load_state
from .textio import load_yaml, read_text, write_text

ZERO_SPAN = "Choose a span longer than zero."
SPAN_TOO_LONG = "The time span is too long"
_NOTHING_STATED = "State what is true in the world, or a standing wish."

_STR_OR_NULL = {"anyOf": [_STR, {"type": "null"}]}
_INTAKE_SCHEMA = _obj(
    status={"type": "string", "enum": ["accepted", "declined", "unclear"]},
    decree=_STR_OR_NULL,
    notes=_arr(_obj(text=_STR, replaces=_STR_OR_NULL)),
    reason=_STR,
)
_COUNT = {"type": "integer", "minimum": 0}
_SPAN_SCHEMA = _obj(years=_COUNT, months=_COUNT, days=_COUNT, reason=_STR)


class Declined(Exception):
    """The text contradicts the world; the message is the reason."""
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class InputRejected(Exception):
    """The input goes back to the user with the message as its error."""
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass
class Intake:
    decree: str | None
    notes: list[tuple[str, str | None]]   # (text, replaces)


def check_span(limits: Limits, span: Span, cal: Calendar | None = None, start: WorldDate | None = None) -> str | None:
    """With the world's calendar and current date, months and days count towards the cap; without, only years."""
    if span.is_zero:
        return ZERO_SPAN
    if cal is not None and start is not None:
        over = not within_limits(cal, start, span, Span(), Span(years=limits.span_max_years))
    else:
        over = span.years > limits.span_max_years or (
            span.years == limits.span_max_years and bool(span.months or span.days))
    return SPAN_TOO_LONG if over else None


def span_words(span: Span) -> str:
    parts = [f"{n} {unit}{'' if n == 1 else 's'}"
             for n, unit in ((span.years, "year"), (span.months, "month"), (span.days, "day")) if n]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " and " + parts[-1]


def _text(app: App, path: str) -> str:
    file = app.world / path
    return read_text(file) if file.exists() else ""


def intake(app: App, text: str) -> Intake:
    """What the text of an Intervention states. Raises Declined or InputRejected."""
    existing = parse_notes(_text(app, NOTES))[0]

    def check(data: dict) -> list[str]:
        if data["status"] != "accepted":
            return []
        return check_wishes([(n["text"], n["replaces"]) for n in data["notes"]], existing, app.limits)

    payload = {"world": load_yaml(_text(app, WORLD)), "world_notes": _text(app, NOTES),
               "boundaries": _text(app, knowledge.BOUNDARIES), "current": _text(app, current.PATH), "text": text}
    data = chron.ask(app.env, "intake", payload, _INTAKE_SCHEMA, check=check)
    if data["status"] == "declined":
        raise Declined(data["reason"])
    if data["status"] == "unclear":
        raise InputRejected(data["reason"])
    decree = (data["decree"] or "").strip() or None
    notes = [(n["text"], n["replaces"]) for n in data["notes"]]
    if decree is None and not notes:
        raise InputRejected(_NOTHING_STATED)
    return Intake(decree, notes)


def choose_span(app: App, decree: str | None) -> Span:
    """The span the model picks, clamped to the limits and announced."""
    limits = app.limits
    payload = {"world": load_yaml(_text(app, WORLD)), "world_notes": _text(app, NOTES),
               "current": _text(app, current.PATH),
               "chronicle": chronicle.last_texts(app.world, limits.chronicle_given), "decree": decree}
    data = chron.ask(app.env, "span", payload, _SPAN_SCHEMA)
    span = Span(data["years"], data["months"], data["days"])
    error = check_span(limits, span, app.calendar, parse_date(load_state(app.world).date))
    if error == ZERO_SPAN:
        span = Span(days=limits.span_min_days)
    elif error == SPAN_TOO_LONG:
        span = Span(years=limits.span_max_years)
    app.progress({"kind": "span", "years": span.years, "months": span.months, "days": span.days})
    return span


def write_notes(app: App, notes: list[tuple[str, str | None]], prompt: int) -> list[str]:
    """Write the notes of a prompt into the tree and return one confirmation line for each."""
    content = _text(app, NOTES)
    lines: list[str] = []
    for note in notes:
        change = apply_notes(parse_notes(content)[0], [note], prompt, app.limits)
        content = change.content
        lines.append(change.summary)
    write_text(app.world / NOTES, content)
    return lines


def _span_for(app: App, span: Span | None, decree: str | None) -> Span:
    """The user's span, checked, or the Chronicler's choice."""
    if span is None:
        return choose_span(app, decree)
    if error := check_span(app.limits, span, app.calendar, parse_date(load_state(app.world).date)):
        raise InputRejected(error)
    return span


def run_observe(app: App, span: Span | None,
                ask_user: Callable[[ChoiceBlock], Choice]) -> step.StepResult:
    return step.run_step(app, _span_for(app, span, None), ask_user=ask_user)


def run_intervene(app: App, text: str, span: Span | None,
                  ask_user: Callable[[ChoiceBlock], Choice]) -> step.StepResult:
    stated = intake(app, text)
    return step.run_step(app, _span_for(app, span, stated.decree), decree=stated.decree, notes=stated.notes,
                         ask_user=ask_user)
