"""World notes (§7.9): `- [n-NN] text (source: P-NNNN)` lines."""
from __future__ import annotations

import re
from dataclasses import dataclass

from .config import Limits

_NOTE_RE = re.compile(r"^- \[([^\]]+)\] (.*?) \(source: ([^)]*)\)\s*$")
_ID_RE = re.compile(r"^n-(\d+)$")


@dataclass
class Note:
    id: str
    text: str
    source: str


@dataclass
class NoteChange:
    content: str   # the whole new world_notes.md
    summary: str   # one line for the message


def render_notes(notes: list[Note]) -> str:
    return "".join(f"- [{n.id}] {n.text} (source: {n.source})\n" for n in notes)


def parse_notes(text: str) -> tuple[list[Note], list[str]]:
    notes: list[Note] = []
    errors: list[str] = []
    for raw in text.split("\n"):
        raw = raw.rstrip("\r")
        if not raw.startswith("- "):
            continue
        m = _NOTE_RE.match(raw)
        if m:
            notes.append(Note(m.group(1), m.group(2).strip(), m.group(3).strip()))
        else:
            errors.append(raw)
    return notes, errors


def clean_note_text(text: str) -> str:
    """One line, single spaces: a note must fit the one-line file format."""
    return " ".join(text.split())


def check_wishes(wishes: list[tuple[str, str | None]], existing: list[Note], limits: Limits) -> list[str]:
    """Problems with the notes Intake returned, as (text, replaces) pairs, worded for Intake to fix."""
    errors: list[str] = []
    ids = {n.id for n in existing}
    replaced: set[str] = set()
    for i, (text, replaces) in enumerate(wishes):
        pfx = f"notes[{i}]: " if len(wishes) > 1 else ""
        text = clean_note_text(text)
        if not text:
            errors.append(f"{pfx}the note text is empty")
        elif len(text) > limits.note_chars:
            errors.append(f"{pfx}the note has {len(text)} characters, cap is {limits.note_chars}; "
                          "shorten it without losing its meaning")
        if replaces is None:
            continue
        if replaces not in ids:
            errors.append(f"{pfx}replaces {replaces!r} is not an existing note id")
        elif replaces in replaced:
            errors.append(f"{pfx}{replaces!r} is already replaced by another note of this text")
        replaced.add(replaces)
    added = sum(1 for _, replaces in wishes if replaces is None)
    if len(existing) + added > limits.notes_max:
        errors.append(f"the file holds {len(existing)} notes and the cap is {limits.notes_max}: set `replaces` "
                      "on enough notes that each takes the place of an existing note, wording it to keep "
                      "any earlier wish that should stand")
    return errors


def apply_notes(existing: list[Note], wishes: list[tuple[str, str | None]], prompt: int,
                limits: Limits) -> NoteChange:
    """The new world_notes.md. A replacing note keeps the id and the place of the note it replaces;
    any other takes the number above the highest. Every written note carries this prompt as its source."""
    notes = list(existing)
    said: list[str] = []
    for text, replaces in wishes:
        text, source = clean_note_text(text), f"P-{prompt:04d}"
        if replaces is None:
            top = max((int(m.group(1)) for n in notes if (m := _ID_RE.match(n.id))), default=0)
            notes.append(Note(f"n-{top + 1:02d}", text, source))
            said.append(f"Noted: {text}")
        else:
            at = next((i for i, n in enumerate(notes) if n.id == replaces), None)
            if at is None:
                raise ValueError(f"no note {replaces!r} to replace")
            notes[at] = Note(replaces, text, source)
            said.append(f"Note {replaces} replaced: {text}")
    problems = validate_notes(notes, limits)
    if problems:
        raise ValueError("; ".join(problems))
    return NoteChange(render_notes(notes), " ".join(said))


def validate_notes(notes: list[Note], limits: Limits) -> list[str]:
    msgs = []
    if len(notes) > limits.notes_max:
        msgs.append(f"{len(notes)} notes, cap is {limits.notes_max}")
    seen: set[str] = set()
    for n in notes:
        if n.id in seen:
            msgs.append(f"duplicate note id '{n.id}'")
        seen.add(n.id)
        if len(n.text) > limits.note_chars:
            msgs.append(f"note [{n.id}] has {len(n.text)} characters, cap is {limits.note_chars}")
    return msgs
