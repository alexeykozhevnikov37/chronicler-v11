"""Canon files (§7.3): parsing, caps, expiry, orphans, duplicate ids."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .calendar import WorldDate, parse_date
from .config import Limits

_LINE_RE = re.compile(
    r"^- \[([^\]]+)\] \(about:([^)]*)\) (.*?) \(source: ([^)]*)\)(?: \[until: ([^\]]+)\])?\s*$")
_HEADINGS = {"world": "world", "boundaries": "boundaries", "decrees": "decrees"}
_TRIPWIRE = "TRIPWIRE:"


@dataclass
class CanonLine:
    id: str
    about: list[str]
    text: str
    source: str
    until: str | None
    tripwire: str | None
    raw_len: int = 0


@dataclass
class CanonFile:
    sections: dict[str, list[CanonLine]] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def all_lines(self) -> list[CanonLine]:
        return [l for lines in self.sections.values() for l in lines]


def _parse_line(raw: str) -> CanonLine | None:
    m = _LINE_RE.match(raw)
    if not m:
        return None
    if m.group(5) is not None:
        try:
            parse_date(m.group(5).strip())
        except ValueError:
            return None
    text = m.group(3).strip()
    tripwire = None
    if _TRIPWIRE in text:
        tripwire = text.split(_TRIPWIRE, 1)[1].strip()
    about = [a.strip() for a in m.group(2).split(",") if a.strip()]
    return CanonLine(m.group(1), about, text, m.group(4).strip(), (m.group(5).strip() if m.group(5) else None), tripwire, len(raw))


def parse_canon(text: str, general: bool) -> CanonFile:
    f = CanonFile()
    if general:
        f.sections = {"world": [], "boundaries": [], "decrees": []}
        current: str | None = None
    else:
        f.sections = {"lines": []}
        current = "lines"
    for raw in text.split("\n"):
        raw = raw.rstrip("\r")
        if general and raw.startswith("#"):
            current = _HEADINGS.get(raw.lstrip("#").strip().lower())
            continue
        if not raw.startswith("- "):
            continue
        line = _parse_line(raw)
        if line is None or current is None:
            f.errors.append(raw)
        else:
            f.sections[current].append(line)
    return f


def check_caps(f: CanonFile, general: bool, limits: Limits) -> list[str]:
    caps = ({"world": limits.canon_world, "boundaries": limits.canon_boundaries,
             "decrees": limits.canon_decrees} if general else {"lines": limits.canon_domain})
    msgs = []
    for name, cap in caps.items():
        n = len(f.sections.get(name, []))
        if n > cap:
            msgs.append(f"canon section '{name}' has {n} lines, cap is {cap}")
    for l in f.all_lines():
        if l.raw_len > limits.canon_line_chars:
            msgs.append(f"canon line [{l.id}] has {l.raw_len} characters, cap is {limits.canon_line_chars}")
    return msgs


def expired(f: CanonFile, today: WorldDate) -> list[str]:
    return [l.id for l in f.all_lines() if l.until and parse_date(l.until) < today]


def orphaned(f: CanonFile, active_ids: set[str]) -> list[str]:
    return [l.id for l in f.all_lines() if l.about and not (set(l.about) & active_ids)]


def duplicate_ids(files: dict[str, CanonFile]) -> list[str]:
    seen: set[str] = set()
    dups: list[str] = []
    for f in files.values():
        for l in f.all_lines():
            if l.id in seen and l.id not in dups:
                dups.append(l.id)
            seen.add(l.id)
    return dups
