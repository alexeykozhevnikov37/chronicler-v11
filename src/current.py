"""The current events chronicle (§5.3), `current.md`."""
from __future__ import annotations

import re

from .config import Limits

PATH = "current.md"

_HEADER_RE = re.compile(r"Current as of (\S+)\.")
_HEADING_RE = re.compile(r"#{1,6}\s")
_SECTION_END_RE = re.compile(r"#{1,2}\s")
_ONGOING_RE = re.compile(r"- (?!:)(\S.*?): +(\S.*)")


def header_date(text: str) -> str | None:
    m = _HEADER_RE.fullmatch(text.split("\n")[0])
    return m.group(1) if m else None


def _ongoing_lines(text: str) -> list[str] | None:
    """The non-blank lines of `## Ongoing`, or None when it is not the first section."""
    lines = text.split("\n")
    start = next((i for i, line in enumerate(lines) if _HEADING_RE.match(line)), None)
    if start is None or lines[start].rstrip() != "## Ongoing":
        return None
    section: list[str] = []
    for line in lines[start + 1:]:
        if _SECTION_END_RE.match(line):
            break
        if line.strip():
            section.append(line)
    return section


def ongoing(text: str) -> list[tuple[str, str]]:
    """(subject, what) of each well-formed line of the Ongoing section."""
    return [(m.group(1), m.group(2).rstrip())
            for line in _ongoing_lines(text) or [] if (m := _ONGOING_RE.fullmatch(line))]


def check(text: str, expected_date: str, limits: Limits) -> list[str]:
    errors: list[str] = []
    header = f"Current as of {expected_date}."
    if text.split("\n")[0] != header:
        errors.append(f"the first line must be '{header}'")
    section = _ongoing_lines(text)
    if section is None:
        errors.append("the first section must be '## Ongoing'")
    else:
        for line in section:
            if not _ONGOING_RE.fullmatch(line):
                errors.append(f"not a line '- <subject>: <what>' under Ongoing: {line!r}")
            elif len(line) > limits.ongoing_chars:
                errors.append(f"an Ongoing line has {len(line)} characters, cap is {limits.ongoing_chars}: "
                              f"{line[:40]!r}")
        if len(section) > limits.ongoing_max:
            errors.append(f"{len(section)} Ongoing lines, cap is {limits.ongoing_max}")
    if len(text) > limits.current_chars:
        errors.append(f"the file has {len(text)} characters, cap is {limits.current_chars}")
    return [f"{PATH}: {e}" for e in errors]
