"""Observations files: the figures of one domain, rewritten by their owner in every tick (spec §7.10)."""
from collections import Counter
from dataclasses import dataclass, field

from .calendar import parse_date
from .config import Limits
from .roles import FOLDER

_HEADER = "The following observations are true on "


def path_of(role: str) -> str:
    return f"observations/{FOLDER[role]}.md"


@dataclass
class Observations:
    date: str | None
    lines: list[str]
    errors: list[str] = field(default_factory=list)


def parse_observations(text: str) -> Observations:
    rows = text.split("\n")
    errors: list[str] = []
    date = None
    first = rows[0] if rows else ""
    if first.startswith(_HEADER) and first.endswith("."):
        candidate = first[len(_HEADER):-1]
        try:
            parse_date(candidate)
            date = candidate
        except ValueError:
            errors.append(f"the header has no Y-MM-DD date: {first!r}")
    else:
        errors.append(f"the first line must be '{_HEADER}<date>.', not {first!r}")
    lines: list[str] = []
    for raw in rows[1:]:
        if not raw.strip():
            continue
        if raw.startswith("- ") and raw[2:].strip():
            lines.append(raw[2:].strip())
        else:
            errors.append(f"a line must start with '- ': {raw.strip()!r}")
    return Observations(date, lines, errors)


def render_observations(date: str, lines: list[str]) -> str:
    return f"{_HEADER}{date}.\n\n" + "".join(f"- {ln}\n" for ln in lines)


def validate_observations(o: Observations, limits: Limits) -> list[str]:
    out = list(o.errors)
    if len(o.lines) > limits.observations_max:
        out.append(f"{len(o.lines)} lines, at most {limits.observations_max} are allowed")
    for ln in o.lines:
        if len(ln) > limits.observation_chars:
            out.append(f"a line has {len(ln)} characters, at most {limits.observation_chars} are allowed: {ln[:40]!r}")
    return out


def changed_rows(before: Observations, after: Observations) -> int:
    """Lines that differ, comparing the two lists as multisets; a reworded line counts once."""
    b, a = Counter(before.lines), Counter(after.lines)
    return max(sum((b - a).values()), sum((a - b).values()))
