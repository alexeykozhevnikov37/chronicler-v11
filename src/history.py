"""The history (§5.4), `history.jsonl`: entries, their checks, search, labels and read counts."""
from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .calendar import Calendar, WorldDate, parse_date
from .config import Limits
from .textio import dump_yaml, load_yaml, read_text, write_text

PATH = "history.jsonl"
READS = "history_reads.yaml"
PENDING = "pending_reads.yaml"   # in .git/chronicler/

_ID_RE = re.compile(r"h-[0-9]{6,}")
_PROMPT_RE = re.compile(r"P-[0-9]+")
_LABEL_RE = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")
_KEYS = {"id", "about", "from", "to", "summary", "description", "recorded", "prompt", "replaces"}


@dataclass
class Entry:
    id: str
    about: list[str]
    from_: str | None
    to: str
    summary: str
    description: str
    recorded: str
    prompt: str
    replaces: str | None = None

    def to_json(self) -> str:
        return json.dumps({"id": self.id, "about": self.about, "from": self.from_, "to": self.to,
                           "summary": self.summary, "description": self.description, "recorded": self.recorded,
                           "prompt": self.prompt, "replaces": self.replaces}, ensure_ascii=False)

    def row(self) -> dict:
        return {"id": self.id, "about": self.about, "from": self.from_, "to": self.to, "summary": self.summary}


def _number(entry_id: str) -> int:
    return int(entry_id[2:])


def _parse_line(line: str) -> Entry:
    d = json.loads(line)
    if not isinstance(d, dict) or set(d) != _KEYS:
        raise ValueError(f"not an object with the keys {', '.join(sorted(_KEYS))}")
    strings = [d[k] for k in ("id", "to", "summary", "description", "recorded", "prompt")]
    strings += [d[k] for k in ("from", "replaces") if d[k] is not None]
    if not (isinstance(d["about"], list) and all(isinstance(x, str) for x in strings + d["about"])):
        raise ValueError("a field has the wrong type")
    if not _ID_RE.fullmatch(d["id"]) or not _PROMPT_RE.fullmatch(d["prompt"]):
        raise ValueError("malformed id or prompt")
    parse_date(d["to"])
    if d["from"] is not None:
        parse_date(d["from"])
    return Entry(from_=d.pop("from"), **d)


def parse(text: str) -> list[Entry]:
    lines = text.split("\n")   # not splitlines: U+2028 may stand unescaped inside a string
    if lines[-1] == "":
        lines.pop()
    entries = []
    for n, line in enumerate(lines, 1):
        try:
            entries.append(_parse_line(line))
        except ValueError as exc:
            raise ValueError(f"{PATH} line {n}: {exc}") from exc
    return entries


def load(world: Path) -> list[Entry]:
    return parse(read_text(Path(world) / PATH))


def replaced(entries: list[Entry]) -> set[str]:
    return {e.replaces for e in entries if e.replaces}


def _date(value: str, cal: Calendar) -> WorldDate | None:
    try:
        d = parse_date(value)
    except ValueError:
        return None
    return d if cal.valid(d) else None


def _is_text(value: object) -> bool:
    """Whether the value is a string that can be written to a UTF-8 file."""
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:   # a lone surrogate
        return False
    return True


def _type_errors(raw: object) -> list[str]:
    """What keeps an entry of a model from being read at all."""
    if not isinstance(raw, dict):
        return ["not an object"]
    errors = [f"'{k}' must be a string" for k in ("to", "summary", "description") if not _is_text(raw.get(k))]
    errors += [f"'{k}' must be a string or null" for k in ("from", "replaces")
               if raw.get(k) is not None and not _is_text(raw[k])]
    about = raw.get("about")
    if not (isinstance(about, list) and all(map(_is_text, about))):
        errors.append("'about' must be a list of strings")
    return errors


def _check_entry(raw: dict, cal: Calendar, today: WorldDate, limits: Limits) -> list[str]:
    errors = []
    about = raw["about"]
    if not 1 <= len(about) <= limits.history_about_max:
        errors.append(f"'about' needs 1 to {limits.history_about_max} labels, it has {len(about)}")
    for label in about:
        if not _LABEL_RE.fullmatch(label):
            errors.append(f"label {label!r} must be lower-case letters, digits and '-'")
        elif len(label) > limits.label_chars:
            errors.append(f"label {label!r} has {len(label)} characters, cap is {limits.label_chars}")
    to = _date(raw["to"], cal)
    if to is None:
        errors.append(f"'to' is not a date of the calendar: {raw['to']!r}")
    elif to > today:
        errors.append(f"'to' {to} is after the current date {today}")
    if raw.get("from") is not None:
        start = _date(raw["from"], cal)
        if start is None:
            errors.append(f"'from' is not a date of the calendar: {raw['from']!r}")
        elif to is not None and start > to:
            errors.append(f"'from' {start} is after 'to' {to}")
    summary = raw["summary"]
    if not 1 <= len(summary) <= limits.history_summary_chars:
        errors.append(f"'summary' needs 1 to {limits.history_summary_chars} characters, it has {len(summary)}")
    if "\n" in summary or "\r" in summary:
        errors.append("'summary' must be one line")
    description = raw["description"]
    if len(description) > limits.history_description_chars:
        errors.append(f"'description' has {len(description)} characters, "
                      f"cap is {limits.history_description_chars}")
    return errors


def check_new(raws: list[dict], entries: list[Entry], cal: Calendar, today: WorldDate,
              limits: Limits) -> list[str]:
    ids = {e.id for e in entries}
    gone = replaced(entries)
    named: set[str] = set()
    errors: list[str] = []
    for n, raw in enumerate(raws, 1):
        found = _type_errors(raw)
        if found:
            errors += [f"entry {n}: {e}" for e in found]
            continue
        found = _check_entry(raw, cal, today, limits)
        target = raw.get("replaces")
        if target is not None:
            if target not in ids:
                found.append(f"'replaces' names no earlier entry: {target!r}")
            elif target in gone or target in named:
                found.append(f"{target} is already replaced; replace the newest entry of the chain")
            named.add(target)
        errors += [f"entry {n}: {e}" for e in found]
    return errors


def append(world: Path, raws: list[dict], recorded: str, prompt: int) -> list[str]:
    path = Path(world) / PATH
    entries = load(world)
    last = _number(entries[-1].id) if entries else 0
    new = [Entry(id=f"h-{n:06d}", about=list(raw["about"]), from_=raw.get("from"), to=raw["to"],
                 summary=raw["summary"], description=raw["description"], recorded=recorded,
                 prompt=f"P-{prompt:04d}", replaces=raw.get("replaces"))
           for n, raw in enumerate(raws, last + 1)]
    data = "".join(e.to_json() + "\n" for e in new).encode("utf-8")   # encode first, as write_text does
    old = path.read_bytes()
    if old and not old.endswith(b"\n"):
        data = b"\n" + data
    with path.open("ab") as f:   # the lines already there stay byte for byte (§5.4)
        f.write(data)
    return [e.id for e in new]


def _latest_first(entries: list[Entry]) -> list[Entry]:
    """By `to`, the most recent first; a tie goes to the higher id."""
    return sorted(entries, key=lambda e: (parse_date(e.to), _number(e.id)), reverse=True)


def find(entries: list[Entry], cal: Calendar, *, about: list[str] | None = None, from_: str | None = None,
         to: str | None = None, text: str | None = None, limit: int) -> tuple[list[Entry], int]:
    """The entries that pass every filter given, without the replaced ones, and the number left out."""
    start = parse_date(from_) if from_ is not None else None
    end = parse_date(to) if to is not None else None
    words = (text or "").casefold().split()
    gone = replaced(entries)

    def passes(e: Entry) -> bool:
        if e.id in gone or (about and not set(about) & set(e.about)):
            return False
        if start is not None and parse_date(e.to) < start:
            return False
        if end is not None and e.from_ is not None and parse_date(e.from_) > end:
            return False
        content = f"{e.summary}\n{e.description}".casefold()
        return all(w in content for w in words)

    found = _latest_first([e for e in entries if passes(e)])
    return found[:limit], max(0, len(found) - limit)


def labels(entries: list[Entry], limit: int) -> list[tuple[str, int]]:
    """The labels in use with their number of entries, the most used first."""
    counts = Counter(label for e in entries for label in set(e.about))
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]


def label_occurs(label: str, text: str) -> bool:
    words = "[- ]".join(map(re.escape, label.split("-")))
    return re.search(rf"(?<!\w){words}(?!\w)", text, re.IGNORECASE) is not None


def prefetch(entries: list[Entry], reads: dict[str, int], texts: list[str], recent_prompts: list[int],
             limits: Limits) -> list[Entry]:
    """The entries whose rows are handed to a call."""
    gone = replaced(entries)
    live = [e for e in entries if e.id not in gone]
    in_use = {label for e in live for label in e.about}
    occurring = {label for label in in_use if any(label_occurs(label, t) for t in texts)}
    named = _latest_first([e for e in live if occurring.intersection(e.about)])
    recent = sorted((e for e in live if int(e.prompt[2:]) in recent_prompts),
                    key=lambda e: _number(e.id), reverse=True)
    read = sorted((e for e in live if reads.get(e.id)),
                  key=lambda e: (reads[e.id], _number(e.id)), reverse=True)
    picked = {e.id: e for e in named + recent + read}   # a dict keeps the first place of each
    return list(picked.values())[:limits.history_prefetch]


def _load_counts(path: Path) -> dict[str, int]:
    return (load_yaml(read_text(path)) or {}) if path.exists() else {}


def _save_counts(path: Path, counts: dict[str, int]) -> None:
    write_text(path, dump_yaml(dict(sorted(counts.items()))))


def load_reads(world: Path) -> dict[str, int]:
    return _load_counts(Path(world) / READS)


def commit_reads(world: Path, local_dir: Path, ids: list[str]) -> None:
    """Add the reads of this prompt, and those that waited for it, to the file that is committed.

    The waiting reads are kept until `clear_pending`: a commit that fails resets the file but not them.
    """
    counts = Counter(load_reads(world))
    counts.update(_load_counts(Path(local_dir) / PENDING))
    counts.update(ids)
    if counts:
        _save_counts(Path(world) / READS, counts)


def clear_pending(local_dir: Path) -> None:
    """Forget the reads that waited; for the caller, once the commit that holds them is made."""
    (Path(local_dir) / PENDING).unlink(missing_ok=True)


def defer_reads(local_dir: Path, ids: list[str]) -> None:
    """Keep the reads of a call that commits nothing."""
    if not ids:
        return
    pending = Path(local_dir) / PENDING
    counts = Counter(_load_counts(pending))
    counts.update(ids)
    _save_counts(pending, counts)
