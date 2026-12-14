"""The knowledge base (§5.2): topic files and the boundaries of the Unknown."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import Limits

DIR = "knowledge"
BOUNDARIES = "knowledge/boundaries.md"
EMPTY_BOUNDARIES = "# Boundaries\nWhat this world deliberately leaves undefined.\n"

_PATH_RE = re.compile(r"knowledge/([a-z0-9-]+)\.md")
_DEVICE_RE = re.compile(r"con|prn|aux|nul|(com|lpt)[0-9]")   # names Windows takes for devices
_BOUNDARY_RE = re.compile(r"- \[(b-[0-9]{2,})\] (\S.*)")


@dataclass(frozen=True)
class Boundary:
    id: str
    text: str


def is_path(path: str) -> bool:
    m = _PATH_RE.fullmatch(path)
    return m is not None and not _DEVICE_RE.fullmatch(m.group(1))


def paths(world: Path) -> list[str]:
    found = (f"{DIR}/{p.name}" for p in (Path(world) / DIR).glob("*.md") if p.is_file())
    return sorted(p for p in found if is_path(p))


def description(text: str) -> str:
    lines = text.split("\n")
    return lines[1] if len(lines) > 1 else ""


def parse_boundaries(text: str) -> list[Boundary]:
    """The well-formed boundary lines below the two first lines."""
    return [Boundary(m.group(1), m.group(2).rstrip())
            for line in text.split("\n")[2:] if (m := _BOUNDARY_RE.fullmatch(line))]


def check_file(path: str, text: str, limits: Limits) -> list[str]:
    errors: list[str] = []
    title = text.split("\n")[0]
    if not (title.startswith("# ") and title[2:].strip()):
        errors.append("the first line must be '# <Title>'")
    covers = description(text)
    if not covers.strip() or covers.startswith("#"):
        errors.append("the second line must say what the file covers")
    elif len(covers) > limits.kb_description_chars:
        errors.append(f"the second line has {len(covers)} characters, cap is {limits.kb_description_chars}")
    if len(text) > limits.kb_file_chars:
        errors.append(f"the file has {len(text)} characters, cap is {limits.kb_file_chars}")
    if path == BOUNDARIES:
        if covers.startswith("- ["):
            errors.append("the second line must say what the file covers, boundary lines come after it")
        errors += _check_boundaries(text, limits)
    return [f"{path}: {e}" for e in errors]


def _check_boundaries(text: str, limits: Limits) -> list[str]:
    errors = [f"not a boundary line '- [b-NN] <what is left undefined>': {line!r}"
              for line in text.split("\n")[2:] if line.strip() and not _BOUNDARY_RE.fullmatch(line)]
    ids = [b.id for b in parse_boundaries(text)]
    errors += [f"duplicate boundary id '{i}'" for i in sorted({i for i in ids if ids.count(i) > 1})]
    if len(ids) > limits.boundaries_max:
        errors.append(f"{len(ids)} boundaries, cap is {limits.boundaries_max}")
    return errors


def check_base(files: dict[str, str], limits: Limits) -> list[str]:
    """Every file of the knowledge base, by path, and the caps on the base as a whole."""
    errors = [e for path in sorted(files) for e in check_file(path, files[path], limits)]
    if len(files) > limits.kb_files:
        errors.append(f"{DIR}: {len(files)} files, cap is {limits.kb_files}")
    total = sum(map(len, files.values()))
    if total > limits.kb_total_chars:
        errors.append(f"{DIR}: {total} characters in all, cap is {limits.kb_total_chars}")
    if BOUNDARIES not in files:
        errors.append(f"{BOUNDARIES}: the file is missing and cannot be deleted")
    return errors
