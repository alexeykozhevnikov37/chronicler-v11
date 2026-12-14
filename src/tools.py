"""The file tools an agent may call (batch read and write), with a read log."""
import copy
import random
import re
from dataclasses import dataclass
from pathlib import Path

from chronicler.config import Limits
from chronicler.observations import path_of as observations_path
from chronicler.policy import PathError, can_read, can_write, classify, normalize_path
from chronicler.reports import report_path
from chronicler.entity import EntityError, dump_entity, parse_entity
from chronicler.roles import CANON_FILE, DOMAIN_ROLES, FOLDER, TECH_FILE, TECH_READ
from chronicler.textio import read_text, write_text


# Almost constant files of every minimal set. A call sends them in the system prompt, behind a cache breakpoint.
STABLE_FILES = ("world.yaml", "canon/general.md")


class ToolError(Exception):
    pass


@dataclass(frozen=True)
class ReadEntry:
    path: str
    cls: str


@dataclass(frozen=True)
class FailedRead:
    path: str
    reason: str


def shared_files(world: Path) -> list[str]:
    """The observations files, then the report files, that exist in the world, in pipeline order."""
    out = []
    for path_of in (observations_path, report_path):
        for role in DOMAIN_ROLES:
            path = path_of(role)
            if (Path(world) / path).is_file():
                out.append(path)
    return out


def minimal_set(role: str, dossier_own: list[str], dossier_foreign: list[str],
                changed_domains: list[str] = (), shared: list[str] = ()) -> list[str]:
    if role == "continuity":
        out = [*STABLE_FILES, "technology/general.yaml"]
        for d in changed_domains:
            if d not in DOMAIN_ROLES:
                continue
            if CANON_FILE[d] is not None:
                out.append(f"canon/{CANON_FILE[d]}.md")
            stem = TECH_FILE[d]
            if stem is not None:
                out.append(f"technology/{stem}.yaml")
    else:
        out = list(STABLE_FILES)
        if CANON_FILE[role] is not None:
            out.append(f"canon/{CANON_FILE[role]}.md")
        out += [f"technology/{s}.yaml" for s in TECH_READ[role]]
        out += list(shared)
        out += list(dossier_own) + list(dossier_foreign)
    return list(dict.fromkeys(out))


_AS_OF_LINE = re.compile(r"^as_of:[ \t]*.*$", re.MULTILINE)


def _with_as_of(text: str, path: str, date: str) -> str:
    """`text` of an entity file with `as_of` set to `date`; everything else stays as it was."""
    text = text.replace("\r\n", "\n")
    end = text.find("\n---\n", 4)
    if text.startswith("---\n") and end >= 0:
        head, tail = text[:end + 1], text[end + 1:]
        new_head, n = _AS_OF_LINE.subn(f"as_of: {date}", head, count=1)
        if n and parse_entity(new_head + tail, path).as_of == date:
            return new_head + tail
    entity = parse_entity(text, path)
    entity.as_of = date
    return dump_entity(entity)


class ToolBox:
    def __init__(self, role: str, world: Path, minimal: list[str], mode: str, limits: Limits,
                 read_only: bool = False, today: str | None = None):
        self.role = role
        self.today = today  # the date `touch_files` sets as `as_of`
        self.world = Path(world)
        self.minimal = list(minimal)
        self.mode = mode
        self.read_mode = mode  # fixed at construction: decides reads and listings, also after begin_revision
        self.read_only = read_only
        self.limits = limits
        self.read_log: list[ReadEntry] = []
        self.written: list[str] = []
        self.failed_reads: list[FailedRead] = []
        self._capped: list[str] = []

    def _resolve(self, path: str, check=None) -> tuple[str, Path]:
        try:
            p = normalize_path(path)
        except PathError as e:
            raise ToolError(str(e)) from e
        if check is not None and not check(self.role, p):
            raise ToolError(f"path {p!r} is not allowed for role {self.role}")
        full = (self.world / p).resolve()
        if not full.is_relative_to(self.world.resolve()):
            raise ToolError(f"path {p!r} resolves outside the world folder")
        return p, full

    def begin_revision(self) -> None:
        self.mode = "revision"
        self._capped = []

    def read_necessary_files(self) -> dict[str, str]:
        out = {}
        for p in self.minimal:
            # A minimal path that is malformed or escapes the world reads as missing ("").
            try:
                _, f = self._resolve(p)
                out[p] = read_text(f) if f.is_file() else ""
            except (ToolError, OSError, UnicodeDecodeError):
                out[p] = ""
        return out

    def _read_one(self, path: str) -> tuple[str, str]:
        p, full = self._resolve(path, lambda r, q: can_read(r, q, self.read_mode))
        if not full.is_file():
            raise ToolError(f"file {p!r} does not exist")
        try:
            text = read_text(full)
        except (OSError, UnicodeDecodeError) as e:
            raise ToolError(f"cannot read {p!r}: {e}") from e
        if p not in self.minimal and all(e.path != p for e in self.read_log):
            self.read_log.append(ReadEntry(p, classify(self.role, p)))
        return p, text

    def read_files(self, paths: list[str]) -> dict:
        """Read several files; a path that fails is reported in `errors` and in `failed_reads`."""
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise ToolError("read_files needs a list of string paths.")
        if len(paths) > self.limits.tool_batch_files:
            raise ToolError(f"read_files takes at most {self.limits.tool_batch_files} paths per call.")
        files: dict[str, str] = {}
        errors: dict[str, str] = {}
        for path in paths:
            try:
                _, text = self._read_one(path)
                files[path] = text
            except ToolError as e:
                errors[path] = str(e)
                self.failed_reads.append(FailedRead(path, str(e)))
        return {"files": files, "errors": errors}

    def list_files(self, folder: str) -> str:
        """One line `<path> | <name> | <type>` per entity file of a domain folder, read from the agent folder.

        A listing is not a read: nothing goes to the read log."""
        folders = set(listable_folders(self.role, self.read_mode))
        if not isinstance(folder, str) or folder not in folders:
            raise ToolError(f"list_files needs one of these folders: {', '.join(sorted(folders))}.")
        lines = []
        for file in sorted((self.world / folder).glob("*.md")):
            if not file.is_file():
                continue
            path = f"{folder}/{file.name}"
            try:
                e = parse_entity(read_text(file), path)
                lines.append(f"{path} | {e.name} | {e.type}")
            except (EntityError, OSError, UnicodeDecodeError):
                lines.append(path)
        return "\n".join(lines) if lines else "(no files)"

    def write_files(self, files: list[dict]) -> list[str]:
        """Write a batch of files, all or none. The error names every bad entry."""
        if self.read_only:
            raise ToolError("A step is paused: this call may not write.")
        if self.mode == "preflight":
            raise ToolError(f"writes are not allowed in {self.mode} mode")
        if not isinstance(files, list):
            raise ToolError("write_files needs a list of {path, content} entries.")
        if len(files) > self.limits.tool_batch_files:
            raise ToolError(f"write_files takes at most {self.limits.tool_batch_files} files per call.")
        problems: list[str] = []
        planned: list[tuple[str, Path, str]] = []
        seen: set[str] = set()
        new_paths: list[str] = []
        for i, entry in enumerate(files):
            if not isinstance(entry, dict) or not isinstance(entry.get("path"), str):
                problems.append(f"entry {i}: needs a string 'path' and a string 'content'")
                continue
            try:
                p, full = self._resolve(entry["path"], can_write)
            except ToolError as e:
                problems.append(f"{entry['path']!r}: {e}")
                continue
            if not isinstance(entry.get("content"), str):
                problems.append(f"{p!r}: content must be a string")
                continue
            if p in seen:
                problems.append(f"{p!r}: listed twice in one batch")
                continue
            seen.add(p)
            if p not in self._capped:
                new_paths.append(p)
            planned.append((p, full, entry["content"]))
        cap = {"explore": self.limits.explore_files}.get(self.mode)
        if cap is not None and len(self._capped) + len(new_paths) > cap:
            problems.append(f"at most {cap} distinct files may be written in {self.mode} mode "
                            f"({len(self._capped)} already written, {len(new_paths)} new in this batch)")
        if problems:
            raise ToolError("Nothing was written. " + "\n".join(problems))
        done: list[str] = []
        for p, full, content in planned:
            try:
                write_text(full, content)
            except (OSError, ValueError) as e:
                raise ToolError(f"cannot write {p!r}: {e}; already written in this batch: "
                                f"{', '.join(done) or 'none'}") from e
            done.append(p)
            if p not in self._capped:
                self._capped.append(p)
            if p not in self.written:
                self.written.append(p)
        return done

    def _check_may_write(self, tool: str) -> None:
        if self.read_only:
            raise ToolError("A step is paused: this call may not write.")
        if self.mode == "preflight":
            raise ToolError(f"writes are not allowed in {self.mode} mode")

    def _check_batch_size(self, tool: str, count: int) -> None:
        if count > self.limits.tool_batch_files:
            raise ToolError(f"{tool} takes at most {self.limits.tool_batch_files} files per call.")

    def _cap_problem(self, path: str) -> str | None:
        """Why the distinct-file cap of a revision or Explore call forbids writing `path`, or None."""
        cap = {"explore": self.limits.explore_files}.get(self.mode)
        if cap is not None and path not in self._capped and len(self._capped) >= cap:
            return (f"at most {cap} distinct files may be written in {self.mode} mode "
                    f"({len(self._capped)} already written)")
        return None

    def _record_write(self, path: str) -> None:
        if path not in self._capped:
            self._capped.append(path)
        if path not in self.written:
            self.written.append(path)

    @staticmethod
    def _outcome(succeeded: list[str], failed: dict[str, str]) -> dict:
        return {"ok": not failed, "succeeded": succeeded, "failed": failed}

    def touch_files(self, paths: list[str]) -> dict:
        """Set `as_of` to today in entity files that need no other change. Each path succeeds or fails on its
        own; the result names the files that succeeded and the reason each other file failed."""
        self._check_may_write("touch_files")
        if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
            raise ToolError("touch_files needs a list of string paths.")
        self._check_batch_size("touch_files", len(paths))
        if not self.today:
            raise ToolError("touch_files has no date to set in this call.")
        succeeded: list[str] = []
        failed: dict[str, str] = {}
        for path in dict.fromkeys(paths):
            try:
                p, full = self._resolve(path, can_write)
                if not full.is_file():
                    raise ToolError(f"file {p!r} does not exist")
                if (problem := self._cap_problem(p)) is not None:
                    raise ToolError(problem)
                try:
                    text = read_text(full)
                    parse_entity(text, p)
                except (EntityError, OSError, UnicodeDecodeError) as e:
                    raise ToolError(f"{p!r} is not an entity file that can be touched: {e}") from e
                write_text(full, _with_as_of(text, p, self.today))
            except ToolError as e:
                failed[path] = str(e)
                continue
            except (OSError, ValueError) as e:
                failed[path] = f"cannot write {path!r}: {e}"
                continue
            self._record_write(p)
            succeeded.append(p)
        return self._outcome(succeeded, failed)

    def replace_in_files(self, edits: list[dict]) -> dict:
        """Replace text in files you own. An edit is `{path, old_text, new_text}`; `old_text` must occur exactly
        once in the file. The edits of one file apply in order and are all or nothing for that file; each file
        succeeds or fails on its own. The result names the files that succeeded and why each other failed."""
        self._check_may_write("replace_in_files")
        if not isinstance(edits, list) or not all(isinstance(e, dict) for e in edits):
            raise ToolError("replace_in_files needs a list of {path, old_text, new_text} entries.")
        by_path: dict[str, list[tuple[int, dict]]] = {}
        failed: dict[str, str] = {}
        for i, edit in enumerate(edits):
            path = edit.get("path")
            if not isinstance(path, str):
                failed[f"entry {i}"] = "needs a string 'path'"
                continue
            by_path.setdefault(path, []).append((i, edit))
        self._check_batch_size("replace_in_files", len(by_path))
        succeeded: list[str] = []
        for path, entries in by_path.items():
            try:
                p, full = self._resolve(path, can_write)
                if not full.is_file():
                    raise ToolError(f"file {p!r} does not exist")
                if (problem := self._cap_problem(p)) is not None:
                    raise ToolError(problem)
                try:
                    text = read_text(full)
                except (OSError, UnicodeDecodeError) as e:
                    raise ToolError(f"cannot read {p!r}: {e}") from e
                for i, edit in entries:
                    old, new = edit.get("old_text"), edit.get("new_text")
                    if not isinstance(old, str) or not isinstance(new, str):
                        raise ToolError(f"edit {i}: needs a string 'old_text' and a string 'new_text'")
                    if not old:
                        raise ToolError(f"edit {i}: 'old_text' is empty")
                    n = text.count(old)
                    if n != 1:
                        raise ToolError(f"edit {i}: 'old_text' " + ("is not in the file" if n == 0 else
                                        f"occurs {n} times; add surrounding text so that it occurs once"))
                    text = text.replace(old, new, 1)
                write_text(full, text)
            except ToolError as e:
                failed[path] = str(e)
                continue
            except (OSError, ValueError) as e:
                failed[path] = f"cannot write {path!r}: {e}"
                continue
            self._record_write(p)
            succeeded.append(p)
        return self._outcome(succeeded, failed)


class RollTool:
    """The Chronicler model's dice: a whole number from a to b inclusive, drawn by the app."""

    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.rolls: list[tuple[int, int, int]] = []

    def roll_rnd(self, a, b) -> str:
        for v in (a, b):
            if isinstance(v, bool) or not isinstance(v, int):
                raise ToolError("roll_rnd needs whole numbers 'a' and 'b'.")
        if a > b:
            raise ToolError(f"roll_rnd needs a <= b, got a={a}, b={b}.")
        n = self.rng.randint(a, b)
        self.rolls.append((a, b, n))
        return str(n)


def render_minimal(files: dict[str, str]) -> str:
    out = []
    for path, text in files.items():
        text = text or "(empty)"
        out.append(f"=== {path} ===\n{text}" + ("" if text.endswith("\n") else "\n"))
    return "".join(out)


TOOL_SCHEMAS: list[dict] = [
    {
        "name": "read_necessary_files",
        "description": "Return the text of every file you are expected to read first: the world definition, "
                       "canon, technology files and your dossier. Missing files come back empty.",
        "strict": True,
        "input_schema": {"type": "object", "properties": {}, "required": [], "additionalProperties": False},
    },
    {
        "name": "read_files",
        "description": "Read several files you are allowed to see, by their paths relative to the world "
                       "folder, for example factions/karth.md. Returns the text of every file that could be "
                       "read under `files`, and the reason each failing path failed under `errors`.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"paths": {"type": "array", "items": {"type": "string"},
                                     "description": "Paths relative to the world folder."}},
            "required": ["paths"],
            "additionalProperties": False,
        },
    },
    {
        "name": "write_files",
        "description": "Create or replace files you own, by their paths relative to the world folder. "
                       "Give the complete new content of every file. The batch is all or nothing: if any "
                       "entry is not allowed, nothing is written and the error names every bad entry.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"files": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Path relative to the world folder."},
                    "content": {"type": "string", "description": "Complete new text of the file."},
                },
                "required": ["path", "content"],
                "additionalProperties": False,
            }}},
            "required": ["files"],
            "additionalProperties": False,
        },
    },
]

LIST_FILES_TOOL_SCHEMA: dict = {
    "name": "list_files",
    "description": "List the entity files of one domain folder, one line per file as "
                   "`path | name | type`, sorted by path. Use it to find a file outside the ones you were "
                   "given and to check that a thing does not exist before you create it. A listing is "
                   "not a read.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"folder": {"type": "string", "enum": [FOLDER[r] for r in DOMAIN_ROLES],
                                  "description": "A domain folder, for example factions."}},
        "required": ["folder"],
        "additionalProperties": False,
    },
}


TOUCH_FILES_TOOL_SCHEMA: dict = {
    "name": "touch_files",
    "description": "Mark entity files you own as current for this period, with no other change: sets their "
                   "`as_of` date to the end of the period. Use it for files that need no change instead of "
                   "writing them again. Each file succeeds or fails on its own; the result lists the files "
                   "that succeeded under `succeeded` and the reason each other file failed under `failed`.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"paths": {"type": "array", "items": {"type": "string"},
                                 "description": "Paths relative to the world folder."}},
        "required": ["paths"],
        "additionalProperties": False,
    },
}

REPLACE_IN_FILES_TOOL_SCHEMA: dict = {
    "name": "replace_in_files",
    "description": "Edit files you own by replacing text, without writing the whole file again. Each edit "
                   "names a file, the exact text to replace (`old_text`, which must occur exactly once in "
                   "the file) and its replacement (`new_text`). The edits of one file apply in order and "
                   "are all or nothing for that file; each file succeeds or fails on its own. The result "
                   "lists the files that succeeded under `succeeded` and the reason each other file "
                   "failed under `failed`.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"edits": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "Path relative to the world folder."},
                "old_text": {"type": "string", "description": "Exact text to replace; it occurs once."},
                "new_text": {"type": "string", "description": "The text that takes its place."},
            },
            "required": ["path", "old_text", "new_text"],
            "additionalProperties": False,
        }}},
        "required": ["edits"],
        "additionalProperties": False,
    },
}


def listable_folders(role: str, mode: str = "tick") -> list[str]:
    """What `list_files` accepts: the domain folders; in an explore call also the chronicle and the
    archive of the role's own folder (exact names, nothing else)."""
    folders = [FOLDER[r] for r in DOMAIN_ROLES]
    if mode == "explore" and role in DOMAIN_ROLES:
        folders += ["chronicle", f"_archive/{FOLDER[role]}"]
    return folders


def tool_schemas(role: str, mode: str = "tick") -> list[dict]:
    """The tools of a sub-agent role: the three file tools, and for a domain role also `list_files`,
    `touch_files` and `replace_in_files`."""
    if role not in DOMAIN_ROLES:
        return list(TOOL_SCHEMAS)
    schema = copy.deepcopy(LIST_FILES_TOOL_SCHEMA)
    schema["input_schema"]["properties"]["folder"]["enum"] = listable_folders(role, mode)
    return TOOL_SCHEMAS + [TOUCH_FILES_TOOL_SCHEMA, REPLACE_IN_FILES_TOOL_SCHEMA, schema]


ROLL_TOOL_SCHEMA: dict = {
    "name": "roll_rnd",
    "description": "Roll a random whole number from a to b inclusive. Use the result as it is.",
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"a": {"type": "integer", "description": "Lowest possible number."},
                       "b": {"type": "integer", "description": "Highest possible number, not below a."}},
        "required": ["a", "b"],
        "additionalProperties": False,
    },
}
