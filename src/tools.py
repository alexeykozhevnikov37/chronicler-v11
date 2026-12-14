"""The tools of the Chronicler model (§7). They are its only way to reach the world.

Arguments come from a model: whatever is wrong with them ends as a ToolError that names the problem.
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import TypeGuard

from . import chronicle, current, history, knowledge
from .blocks import Choice, ChoiceBlock, check_block, result_of
from .calendar import Calendar, WorldDate, parse_date
from .config import Limits
from .textio import read_text, write_text

_CHRONICLE_RE = re.compile(r"chronicle/[A-Za-z0-9_-][A-Za-z0-9._-]*\.md")
_FOLDERS = (knowledge.DIR, chronicle.DIR)
_ENTRY_KEYS = {"about", "from", "to", "summary", "description", "replaces"}
_STOP_ASKING = "Do not ask again. Steer events away from this boundary."
LINKED = "a link leads it away from its place in the world"

_FILE_TOOLS = ("read_files", "list_files", "write_files", "replace_in_files")
_PAST_TOOLS = ("delete_files", "history_find", "history_read", "history_add")
_TOOLS = {
    "step": (*_FILE_TOOLS, *_PAST_TOOLS, "ask_user"),
    "explore": (*_FILE_TOOLS, *_PAST_TOOLS, "clarify"),
    "genesis-world": (*_FILE_TOOLS, "history_add"),
}


class ToolError(Exception):
    """A refused call; the message is returned to the model."""


# --- schemas ----------------------------------------------------------------

_STR = {"type": "string"}
_STRINGS = {"type": "array", "items": _STR}


def _object(properties: dict, optional: tuple[str, ...] = ()) -> dict:
    return {"type": "object", "properties": properties, "additionalProperties": False,
            "required": [k for k in properties if k not in optional]}


def _objects(properties: dict, optional: tuple[str, ...] = ()) -> dict:
    return {"type": "array", "items": _object(properties, optional)}


def _schema(name: str, limits: Limits) -> dict:
    nullable = {"type": ["string", "null"]}
    description, properties, optional = {
        "read_files": (
            f"Read knowledge files, current.md and chronicle entries, at most {limits.tool_batch_files} paths.",
            {"paths": _STRINGS}, ()),
        "list_files": (
            "List a folder, one line per file; a knowledge file with its description.",
            {"folder": {"type": "string", "enum": list(_FOLDERS)}}, ()),
        "write_files": (
            f"Write whole knowledge files and current.md, at most {limits.tool_batch_files}. All or nothing.",
            {"files": _objects({"path": _STR, "content": _STR})}, ()),
        "replace_in_files": (
            "Replace text in knowledge files and current.md. old_text must occur exactly once. The edits of one "
            "file are all or nothing; each file succeeds or fails on its own.",
            {"edits": _objects({"path": _STR, "old_text": _STR, "new_text": _STR})}, ()),
        "delete_files": (
            f"Delete knowledge files. {knowledge.BOUNDARIES} cannot be deleted.",
            {"paths": _STRINGS}, ()),
        "history_find": (
            "Search the history; give at least one filter. about: entries with any of these labels. from, to: "
            "entries whose time overlaps the range. text: words that must all occur. Returns at most "
            f"{limits.history_find_max} rows, the most recent first.",
            {"about": _STRINGS, "from": _STR, "to": _STR, "text": _STR, "limit": {"type": "integer"}},
            ("about", "from", "to", "text", "limit")),
        "history_read": (
            f"Read whole history entries by id, at most {limits.history_read_batch}.",
            {"ids": _STRINGS}, ()),
        "history_add": (
            f"Add history entries, at most {limits.history_add_batch}. All or nothing. 'replaces' is the id of an "
            "earlier entry that this one corrects or completes.",
            {"entries": _objects({"about": _STRINGS, "from": nullable, "to": _STR, "summary": _STR,
                                  "description": _STR, "replaces": _STR}, ("replaces",))}, ()),
        "ask_user": (
            f"Ask the user about a boundary of the Unknown: a brief of at most {limits.brief_sentences} sentences "
            f"that ends with the question, and {limits.choice_options} options of at most {limits.option_chars} "
            "characters.",
            {"boundary": _STR, "brief": _STR, "options": _STRINGS}, ()),
        "clarify": (
            "Ask the user one clarifying question.",
            {"question": _STR}, ()),
    }[name]
    return {"name": name, "description": description, "strict": True,
            "input_schema": _object(properties, optional)}


# --- arguments --------------------------------------------------------------

def inside(world: Path, path: str) -> bool:
    """Whether the path, with every link followed, is still its own place in the world."""
    try:
        return (world / path).resolve() == world.resolve() / path
    except (OSError, RuntimeError):   # RuntimeError: a symlink loop before Python 3.13
        return False


def _is_text(value: object) -> TypeGuard[str]:
    """Whether the value is a string that can be written as UTF-8."""
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:   # a lone surrogate
        return False
    return True


def _known_keys(value: dict, keys, what: str) -> None:
    unknown = [k for k in value if k not in keys]
    if unknown:
        raise ToolError(f"{what}: unknown field {', '.join(map(repr, unknown))}")


def _text(args: dict, key: str) -> str:
    value = args.get(key)
    if not _is_text(value):
        raise ToolError(f"'{key}' must be a string")
    return value


def _list(args: dict, key: str, cap: int | None = None) -> list:
    value = args.get(key)
    if not isinstance(value, list):
        raise ToolError(f"'{key}' must be a list")
    if cap is not None and len(value) > cap:
        raise ToolError(f"'{key}' has {len(value)} items; at most {cap} in one call")
    return value


def _strings(args: dict, key: str, cap: int | None = None) -> list[str]:
    value = _list(args, key, cap)
    if not all(map(_is_text, value)):
        raise ToolError(f"'{key}' must be a list of strings")
    return value


def _records(args: dict, key: str, fields: tuple[str, ...], cap: int | None = None) -> list[dict]:
    """A list of objects whose fields are all strings."""
    value = _list(args, key, cap)
    for n, item in enumerate(value, 1):
        if not (isinstance(item, dict) and set(item) == set(fields) and all(map(_is_text, item.values()))):
            raise ToolError(f"'{key}' item {n} must be an object with the strings {', '.join(fields)}")
    return value


def _lf(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _stored(text: str) -> str:
    """The text as the tools store it: `\n` line ends and one trailing newline."""
    return _lf(text).rstrip("\n") + "\n"


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _writable(path: str) -> bool:
    return knowledge.is_path(path) or path == current.PATH


def _readable(path: str) -> bool:
    return _writable(path) or _CHRONICLE_RE.fullmatch(path) is not None


# --- the tools --------------------------------------------------------------

class WorldTools:
    """The tools of one run of a call, and the record of what it did with them."""

    def __init__(self, world: Path, kind: str, limits: Limits, cal: Calendar, today: WorldDate, prompt: int, *,
                 known_world: bool = False, ask_user: Callable[[ChoiceBlock], Choice] | None = None,
                 clarify: Callable[[str], str] | None = None, settled: dict | None = None):
        self.world = Path(world)
        self.kind = kind
        self.limits = limits
        self.cal = cal
        self.today = today   # the latest date a history entry may end on
        self.prompt = prompt
        self.known_world = known_world
        self._ask = ask_user
        self._question = clarify
        self._names = _TOOLS[kind]
        self._settled = settled or {"inquiries": [], "clarification": None}
        self.counts: dict[str, int] = {}
        self.written: list[str] = []
        self.reads: list[str] = []
        self.added: list[str] = []
        self.inquiries: list[dict] = []
        self.clarification: dict | None = None

    def schemas(self) -> list[dict]:
        return [_schema(name, self.limits) for name in self._names]

    def call(self, name: str, args) -> str:
        if name not in self._names:
            raise ToolError(f"Unknown tool: {name}")
        self.counts[name] = self.counts.get(name, 0) + 1
        if not isinstance(args, dict):
            raise ToolError(f"Input of {name} must be an object.")
        _known_keys(args, _schema(name, self.limits)["input_schema"]["properties"], name)
        return getattr(self, f"_{name}")(args)

    def settled_now(self) -> dict:
        """What the user has settled so far, for another run of this call."""
        return {"inquiries": [*self._settled["inquiries"], *self.inquiries],
                "clarification": self.clarification or self._settled["clarification"]}

    # files

    def _inside(self, path: str) -> bool:
        return inside(self.world, path)

    def _require_inside(self, path: str) -> None:
        if not self._inside(path):
            raise ToolError(f"{path}: {LINKED}")

    def _is_file(self, path: str) -> bool:
        try:
            return (self.world / path).is_file()
        except OSError:   # a name the file system does not take
            return False

    def _touch(self, path: str) -> None:
        if path not in self.written:
            self.written.append(path)

    def _read_files(self, args: dict) -> str:
        files: dict[str, str] = {}
        errors: dict[str, str] = {}
        for path in _strings(args, "paths", self.limits.tool_batch_files):
            if not _readable(path):
                errors[path] = "not a readable path: a knowledge file, current.md or a chronicle entry"
            elif not self._inside(path):
                errors[path] = LINKED
            elif not self._is_file(path):
                errors[path] = "no such file"
            else:
                files[path] = read_text(self.world / path)
        return _json({"files": files, "errors": errors})

    def _list_files(self, args: dict) -> str:
        folder = _text(args, "folder")
        if folder not in _FOLDERS:
            raise ToolError(f"'folder' must be one of {', '.join(_FOLDERS)}, not {folder!r}")
        self._require_inside(folder)
        if folder == knowledge.DIR:
            return "\n".join(f"{p} | {knowledge.description(read_text(self.world / p))}"
                             for p in knowledge.paths(self.world) if self._inside(p))
        found = (f"{folder}/{p.name}" for p in (self.world / folder).glob("*.md"))
        return "\n".join(sorted(p for p in found if _CHRONICLE_RE.fullmatch(p) and self._inside(p)))

    def _write_files(self, args: dict) -> str:
        files = _records(args, "files", ("path", "content"), self.limits.tool_batch_files)
        texts: dict[str, str] = {}
        errors: list[str] = []
        for item in files:
            path = item["path"]
            if not _writable(path):
                errors.append(f"{path}: not a writable path: a knowledge file 'knowledge/<name>.md' "
                              "(lower-case letters, digits, '-') or current.md")
            elif path in texts:
                errors.append(f"{path}: given twice in one batch")
            elif not self._inside(path):
                errors.append(f"{path}: {LINKED}")
            texts[path] = _stored(item["content"])
        if errors:
            raise ToolError("Nothing was written. " + "; ".join(errors))
        self._write_all(texts)
        return _json({"written": list(texts)})

    def _write_all(self, texts: dict[str, str]) -> None:
        """Write every file or, when the file system refuses one, none."""
        before: dict[str, bytes | None] = {}
        path = ""
        try:
            for path, text in texts.items():
                file = self.world / path
                before[path] = file.read_bytes() if file.exists() else None
                write_text(file, text)
        except OSError as exc:
            for done, data in before.items():
                with suppress(OSError):
                    if data is None:
                        (self.world / done).unlink(missing_ok=True)
                    else:
                        (self.world / done).write_bytes(data)
            raise ToolError(f"Nothing was written. {path}: {exc.strerror}") from exc
        for path in texts:
            self._touch(path)

    def _replace_in_files(self, args: dict) -> str:
        by_path: dict[str, list[dict]] = {}
        for edit in _records(args, "edits", ("path", "old_text", "new_text")):
            by_path.setdefault(edit["path"], []).append(edit)
        succeeded: list[str] = []
        failed: dict[str, str] = {}
        for path, edits in by_path.items():
            try:
                self._write_all({path: self._replaced(path, edits)})
                succeeded.append(path)
            except ToolError as exc:
                failed[path] = str(exc)
        return _json({"succeeded": succeeded, "failed": failed})

    def _replaced(self, path: str, edits: list[dict]) -> str:
        """The text of a file after its edits, each applied to the result of the one before."""
        if not _writable(path):
            raise ToolError("not a writable path: a knowledge file or current.md")
        if not self._inside(path):
            raise ToolError(LINKED)
        if not self._is_file(path):
            raise ToolError("no such file")
        text = read_text(self.world / path)
        for n, edit in enumerate(edits, 1):
            old = _lf(edit["old_text"])
            at = text.find(old)
            if not old or at < 0:
                raise ToolError(f"edit {n}: old_text is empty or does not occur; no edit of this file was made")
            if text.find(old, at + 1) >= 0:
                raise ToolError(f"edit {n}: old_text occurs more than once; no edit of this file was made")
            text = text[:at] + _lf(edit["new_text"]) + text[at + len(old):]
        return _stored(text)

    def _delete_files(self, args: dict) -> str:
        paths = list(dict.fromkeys(_strings(args, "paths")))
        errors: list[str] = []
        for path in paths:
            if path == knowledge.BOUNDARIES:
                errors.append(f"{path}: cannot be deleted")
            elif not knowledge.is_path(path):
                errors.append(f"{path}: only knowledge files can be deleted")
            elif not self._inside(path):
                errors.append(f"{path}: {LINKED}")
            elif not self._is_file(path):
                errors.append(f"{path}: no such file")
        if errors:
            raise ToolError("Nothing was deleted. " + "; ".join(errors))
        self._delete_all(paths)
        return _json({"deleted": paths})

    def _delete_all(self, paths: list[str]) -> None:
        """Delete every file or, when the file system refuses one, none."""
        before: dict[str, bytes] = {}
        path = ""
        try:
            for path in paths:
                file = self.world / path
                before[path] = file.read_bytes()
                file.unlink()
        except OSError as exc:
            for done, data in before.items():
                with suppress(OSError):
                    if not (self.world / done).exists():
                        (self.world / done).write_bytes(data)
            raise ToolError(f"Nothing was deleted. {path}: {exc.strerror}") from exc
        for path in paths:
            self._touch(path)

    # history

    def _history(self) -> list[history.Entry]:
        self._require_inside(history.PATH)
        return history.load(self.world)

    def _day(self, args: dict, key: str) -> str | None:
        if args.get(key) is None:
            return None
        value = _text(args, key)
        try:
            valid = self.cal.valid(parse_date(value))
        except ValueError:
            valid = False
        if not valid:
            raise ToolError(f"'{key}' is not a date of the calendar (Y-MM-DD): {value!r}")
        return value

    def _history_find(self, args: dict) -> str:
        about = _strings(args, "about") if args.get("about") is not None else []
        words = _text(args, "text") if args.get("text") is not None else ""
        start, end = self._day(args, "from"), self._day(args, "to")
        limit = args.get("limit")
        if limit is None:
            limit = self.limits.history_find_max
        elif type(limit) is not int:
            raise ToolError("'limit' must be a whole number")
        if not (about or words.strip() or start or end):
            raise ToolError("history_find needs at least one filter: about, from, to or text")
        found, left_out = history.find(self._history(), self.cal, about=about, from_=start, to=end,
                                       text=words, limit=max(1, min(limit, self.limits.history_find_max)))
        return _json({"rows": [e.row() for e in found], "left_out": left_out})

    def _history_read(self, args: dict) -> str:
        ids = dict.fromkeys(_strings(args, "ids", self.limits.history_read_batch))
        by_id = {e.id: e for e in self._history()}
        found = [by_id[i] for i in ids if i in by_id]
        self.reads += [e.id for e in found]
        return _json({"entries": [json.loads(e.to_json()) for e in found],
                      "errors": {i: "no such entry" for i in ids if i not in by_id}})

    def _history_add(self, args: dict) -> str:
        genesis = self.kind == "genesis-world"
        if genesis and not self.known_world:
            raise ToolError("A new world has no recorded past; its history is established later.")
        raws = _list(args, "entries", self.limits.history_add_batch)
        if genesis and len(self.added) + len(raws) > self.limits.genesis_history:
            raise ToolError(f"Genesis records at most {self.limits.genesis_history} history entries; "
                            f"{len(self.added)} are recorded and this call adds {len(raws)}.")
        errors = [f"entry {n}: unknown field {k!r}"
                  for n, raw in enumerate(raws, 1) if isinstance(raw, dict) for k in raw if k not in _ENTRY_KEYS]
        errors += history.check_new(raws, self._history(), self.cal, self.today, self.limits)
        if errors:
            raise ToolError("Nothing was added. " + "; ".join(errors))
        ids = history.append(self.world, raws, str(self.today), self.prompt) if raws else []
        self.added += ids
        return _json({"ids": ids})

    # the user

    def _ask_user(self, args: dict) -> str:
        boundary, brief = _text(args, "boundary"), _text(args, "brief").strip()
        options = [o.strip() for o in _strings(args, "options")]
        asked = self.settled_now()["inquiries"]
        if any(i["boundary"] == boundary for i in asked):
            raise ToolError(f"{boundary!r} was already asked about. {_STOP_ASKING}")
        if len(asked) >= self.limits.inquiries_per_step:
            raise ToolError(f"A step has at most {self.limits.inquiries_per_step} inquiries. {_STOP_ASKING}")
        self._require_inside(knowledge.BOUNDARIES)
        known = knowledge.parse_boundaries(read_text(self.world / knowledge.BOUNDARIES))
        if boundary not in {b.id for b in known}:
            raise ToolError(f"Unknown boundary: {boundary!r}; {knowledge.BOUNDARIES} has no such line")
        errors = check_block(brief, options, self.limits)
        if errors:
            raise ToolError("Nothing was asked: " + "; ".join(errors))
        result = result_of(self._ask(ChoiceBlock(brief, options, boundary)))
        self.inquiries.append({"boundary": boundary, "brief": brief, "options": options, **result})
        return _json(result)

    def _clarify(self, args: dict) -> str:
        question = _text(args, "question").strip()
        if not question:
            raise ToolError("'question' is empty")
        asked = sum(1 for c in (self._settled["clarification"], self.clarification) if c)
        if asked >= self.limits.explore_questions:
            raise ToolError("The clarifying question was already asked; answer with what you know.")
        reply = self._question(question)
        self.clarification = {"question": question, "reply": reply}
        return _json({"reply": reply})
