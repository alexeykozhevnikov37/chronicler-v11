"""Lint of the working tree (§10): the checks after a step, an Explore and the Genesis world call.

The files read here may have been altered outside the tools: whatever is wrong with them ends as a message.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import current, history, knowledge
from .calendar import Calendar, WorldDate, parse_date
from .config import Limits
from .gitops import Repo
from .tools import LINKED, inside

_NOTES = "world_notes.md"
_APP_FILES = ("world.yaml", "state.yaml", history.READS)
_APP_FOLDERS = ("genesis/", "chronicle/")
_APP_ONLY = "this file is written by the application only"
_MISSING = "missing"


def lint_tree(world: Path, repo: Repo, base: str, limits: Limits, cal: Calendar, *, current_date: str, today: str,
              notes_text: str) -> list[str]:
    """What is wrong with the tree that a prompt started from `base`; every message starts with `<path>: `.

    `current_date` is the date of the header of current.md, `today` the latest `to` of a history entry, and
    `notes_text` what world_notes.md must hold.
    """
    world = Path(world)
    changed = repo.changed_paths(base)

    # what the application alone writes, and what does not belong to the world
    by_app = [p for p in changed if p in _APP_FILES or p.startswith(_APP_FOLDERS)]
    errors = [f"{p}: {_APP_ONLY}" for p in by_app]
    notes, _ = _read(world, _NOTES)
    if notes != notes_text:
        errors.append(f"{_NOTES}: {_APP_ONLY}")
    own = {p for p in changed if knowledge.is_path(p) or p in (current.PATH, history.PATH)}
    errors += [f"{p}: not a file of the world" for p in changed if p not in own and p not in by_app and p != _NOTES]

    # the text files
    kb_paths = knowledge.paths(world)
    texts: dict[str, str] = {}
    for path in sorted(own | {*kb_paths, current.PATH, history.PATH}):
        text, problem = _read(world, path)
        if text is None:
            # a knowledge file that is gone was deleted; check_base knows the one that must stay
            if problem != _MISSING or not knowledge.is_path(path):
                errors.append(f"{path}: {problem}")
            continue
        texts[path] = text
        if path in own:
            if "\r" in text:
                errors.append(f"{path}: the file has '\\r' line ends, use '\\n'")
            if text and not text.endswith("\n"):
                errors.append(f"{path}: the file does not end with a newline")

    # the stores; a knowledge file that cannot be read is reported above and stands in as a sound one
    base_files = {p: _plain(texts[p]) if p in texts else knowledge.EMPTY_BOUNDARIES for p in kb_paths}
    errors += knowledge.check_base(base_files, limits)
    if current.PATH in texts:
        errors += current.check(_plain(texts[current.PATH]), current_date, limits)
    if history.PATH in texts:
        errors += _check_history(repo.show(base, history.PATH) or "", texts[history.PATH], cal,
                                 parse_date(today), limits)
    return errors


def _read(world: Path, path: str) -> tuple[str | None, str | None]:
    """The text of a file exactly as it stands, or None and what keeps it from being read."""
    if not inside(world, path):
        return None, LINKED
    try:
        if not (world / path).is_file():
            return None, _MISSING
        return (world / path).read_bytes().decode("utf-8"), None
    except UnicodeDecodeError:
        return None, "not UTF-8 text"
    except OSError as exc:
        return None, f"cannot be read: {exc.strerror}"


def _plain(text: str) -> str:
    """The text as the app reads it, so that a BOM or `\r\n` is not reported again by every check."""
    return text.removeprefix("﻿").replace("\r\n", "\n")


def _lines(text: str) -> list[str]:
    lines = text.split("\n")   # not splitlines: U+2028 may stand unescaped inside a string
    if lines[-1] == "":
        lines.pop()
    return lines


def _check_history(before: str, now: str, cal: Calendar, today: WorldDate, limits: Limits) -> list[str]:
    """Only whole valid lines may be added at the end of what was there `before`."""
    if not now.startswith(before):
        return [f"{history.PATH}: earlier lines were changed"]
    old = len(_lines(before))
    entries: list[history.Entry] = []
    errors: list[str] = []
    last = 0   # the number of the line before
    for n, line in enumerate(_lines(now), 1):
        try:
            entry = history.parse_line(line)
        except (ValueError, RecursionError) as exc:
            errors.append(f"line {n}: {exc}")
            last += 1
            continue
        if n <= old:
            last = int(entry.id[2:])
        else:
            last += 1
            if entry.id != f"h-{last:06d}":
                errors.append(f"line {n}: the id must be h-{last:06d}, not {entry.id}")
            # against the entries before it: an entry may replace one that the same prompt added
            errors += [f"line {n}: {e.removeprefix('entry 1: ')}"
                       for e in history.check_new([json.loads(line)], entries, cal, today, limits)]
        entries.append(entry)
    return [f"{history.PATH}: {e}" for e in errors]
