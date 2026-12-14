"""World calendar: dates (Y-MM-DD), spans, date arithmetic.

A date before year 1 has a negative year; there is no year 0. Arithmetic is defined for years from 1 only.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_DATE_RE = re.compile(r"(-?[0-9]+)-([0-9]{2})-([0-9]{2})")
_SPAN_RE = re.compile(r"(?:([0-9]+)y)?(?:([0-9]+)m)?(?:([0-9]+)d)?(?=\s|$)", re.IGNORECASE)


@dataclass(frozen=True, order=True)
class WorldDate:
    year: int
    month: int
    day: int

    def __str__(self) -> str:
        return f"{self.year}-{self.month:02d}-{self.day:02d}"


def parse_date(text: str) -> WorldDate:
    m = _DATE_RE.fullmatch(text) if isinstance(text, str) else None
    if not m:
        raise ValueError(f"not a Y-MM-DD date: {text!r}")
    year = int(m.group(1))
    if year == 0:
        raise ValueError(f"there is no year 0: {text!r}")
    return WorldDate(year, int(m.group(2)), int(m.group(3)))


@dataclass(frozen=True)
class Span:
    years: int = 0
    months: int = 0
    days: int = 0

    @property
    def is_zero(self) -> bool:
        return not (self.years or self.months or self.days)


def parse_span(text: str) -> tuple[Span, str] | None:
    m = _SPAN_RE.match(text)
    if not m or not any(g is not None for g in m.groups()):
        return None
    y, mo, d = (int(g) if g is not None else 0 for g in m.groups())
    return Span(y, mo, d), text[m.end():].strip()


@dataclass(frozen=True)
class Period:
    """A stretch of time: start exclusive, end inclusive."""
    start: WorldDate
    end: WorldDate

    def contains(self, d: WorldDate) -> bool:
        return self.start < d <= self.end


def period_dict(cal: "Calendar", period: Period) -> dict:
    """The period as shown to agents and kept in records: the first day inside it and its last day."""
    return {"from": str(cal.add_days(period.start, 1)), "to": str(period.end)}


STANDARD_MONTHS = (("January", 31), ("February", 28), ("March", 31), ("April", 30), ("May", 31), ("June", 30),
                   ("July", 31), ("August", 31), ("September", 30), ("October", 31), ("November", 30),
                   ("December", 31))
STANDARD_SEASONS = (("Winter", ("December", "January", "February")), ("Spring", ("March", "April", "May")),
                    ("Summer", ("June", "July", "August")), ("Autumn", ("September", "October", "November")))


def is_standard(cal: dict) -> bool:
    """Whether a calendar dict (`months`, `seasons`) is the standard one of the Genesis prompt."""
    months = tuple((m["name"], m["days"]) for m in cal["months"])
    seasons = tuple((s["name"], tuple(s["months"])) for s in cal.get("seasons") or [])
    return months == STANDARD_MONTHS and seasons == STANDARD_SEASONS


class Calendar:
    def __init__(self, months: list[tuple[str, int]], seasons: list[tuple[str, list[int]]]):
        self.months = list(months)
        self.seasons = list(seasons)

    @classmethod
    def from_world(cls, world_yaml: dict) -> "Calendar":
        cal = world_yaml["calendar"]
        months = [(m["name"], int(m["days"])) for m in cal["months"]]
        index = {name: i + 1 for i, (name, _) in enumerate(months)}
        seasons = []
        for s in cal.get("seasons") or []:
            idx = [index[x] if isinstance(x, str) else int(x) for x in s["months"]]
            seasons.append((s["name"], idx))
        return cls(months, seasons)

    @property
    def year_days(self) -> int:
        return sum(n for _, n in self.months)

    def valid(self, d: WorldDate) -> bool:
        return (d.year != 0 and 1 <= d.month <= len(self.months)
                and 1 <= d.day <= self.months[d.month - 1][1])

    def _ordinal(self, d: WorldDate) -> int:
        before = sum(n for _, n in self.months[: d.month - 1])
        return d.year * self.year_days + before + d.day - 1

    def _from_ordinal(self, n: int) -> WorldDate:
        year, rem = divmod(n, self.year_days)
        for i, (_, days) in enumerate(self.months):
            if rem < days:
                return WorldDate(year, i + 1, rem + 1)
            rem -= days
        raise AssertionError("unreachable")

    def add_days(self, d: WorldDate, n: int) -> WorldDate:
        return self._from_ordinal(self._ordinal(d) + n)

    def add(self, d: WorldDate, s: Span) -> WorldDate:
        year = d.year + s.years
        carry, month0 = divmod(d.month - 1 + s.months, len(self.months))
        year += carry
        day = min(d.day, self.months[month0][1])
        return self.add_days(WorldDate(year, month0 + 1, day), s.days)

    def days_between(self, a: WorldDate, b: WorldDate) -> int:
        return self._ordinal(b) - self._ordinal(a)

    def season_of(self, d: WorldDate) -> str:
        for name, months in self.seasons:
            if d.month in months:
                return name
        return ""


def within_limits(cal: Calendar, start: WorldDate, span: Span,
                  min_span: Span, max_span: Span) -> bool:
    def days(s: Span) -> int:
        return cal.days_between(start, cal.add(start, s))
    return days(min_span) <= days(span) <= days(max_span)
