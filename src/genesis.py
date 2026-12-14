"""Genesis: from a premise to a world repository (§5, §6, §10.8, §17.2)."""
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

import yaml

from . import chron
from .brief import build_continuity_brief
from .calendar import Calendar, Period, parse_date
from .call import CallContext, run_continuity_call
from .canon import check_caps, parse_canon
from .chron import ChronEnv
from .config import Settings, world_config
from .entity import EntityError, parse_entity, validate_entity
from .gitops import Repo
from .inbox import Inbox, save_inbox
from .index import build_index, write_index
from .lint import lint_world, unresolved_ids
from .observations import parse_observations, path_of, validate_observations
from .policy import PathError, normalize_path
from .prompts import genesis_kind
from .record import PassRecord, write_record
from .report import _STR, _arr, _obj
from .roles import CANON_FILE, DOMAIN_ROLES, owner_of
from .runner import CallFailed, Stopped
from .state import load_state
from .technology import parse_tech, validate_tech
from .textio import dump_yaml, load_yaml, read_text, write_text
from .world import SHEET_SCHEMA, check_sheet, notes_lines, validate_world_yaml
from .worlds import AGENTS_DIR, GENESIS_DEBUG, GENESIS_MARKER, remove_tree, clean_unfinished, world_id

TECH_FILES = ("general", "arcana", "population", "economy", "culture", "factions", "conflicts")
WORLD_PATHS = ("world.yaml", "state.yaml", *(f"technology/{n}.yaml" for n in TECH_FILES))
GENERAL_CANON = "canon/general.md"
IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}

_YAML_ERRORS = (yaml.YAMLError, ValueError, TypeError, AttributeError)
_TURN_SCHEMA = _obj(question={"anyOf": [_STR, {"type": "null"}]},
                    sheet={"anyOf": [SHEET_SCHEMA, {"type": "null"}]})
_FILES_SCHEMA = _obj(files=_arr(_obj(path=_STR, content=_STR)))


@dataclass
class Premise:
    name: str
    description: str
    image: tuple[str, bytes] | None = None


@dataclass
class Question:
    text: str


@dataclass
class Sheet:
    data: dict


class GenesisFailed(Exception):
    """Genesis stopped; the message is for the user."""


def _text(content: str) -> str:
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    return text if text.endswith("\n") or not text else text + "\n"


class GenesisFlow:
    def __init__(self, settings: Settings, client, progress: Callable[[dict], None],
                 stop: threading.Event):
        self.settings = settings
        self.client = client
        self.progress = progress
        self.stop = stop
        self.call_log: list[dict] = []
        self.env = ChronEnv(client, settings.models, settings.effort, settings.prompts_dir,
                            settings.limits, progress, stop.is_set, self.call_log, settings.units,
                            settings.tone_dir, settings.tone, settings.tone_note)
        self.premise: Premise | None = None
        self.sheet: Sheet | None = None
        self._log: list[dict] = []      # {"question", "answer"} and {"change"} entries, in order
        self._asked = 0                 # questions answered in the current round
        self._pending: str | None = None

    def set_units(self, units: str) -> None:
        """The measuring system for the calls from now on."""
        self.settings = replace(self.settings, units=units)
        self.env.units = units

    def set_tone(self, tone: str, note: str = "") -> None:
        """The tone for the calls from now on."""
        self.settings = replace(self.settings, tone=tone, tone_note=note)
        self.env.tone, self.env.tone_note = tone, note

    # ---- the conversation ------------------------------------------------
    def _checked(self, p: Premise) -> Premise:
        """The premise with trimmed text, or ValueError naming what is wrong (all but the name's id)."""
        name, description = p.name.strip(), p.description.strip()
        if not name:
            raise ValueError("the world name must not be empty")
        if not description:
            raise ValueError("the description must not be empty")
        if p.image is not None and p.image[0] not in IMAGE_EXT:
            raise ValueError("the map must be a PNG, JPEG, GIF or WebP picture")
        return Premise(name, description, p.image)

    def start(self, p: Premise) -> Question | Sheet:
        premise = self._checked(p)
        name = premise.name
        wid = world_id(name)
        clean_unfinished(self.settings)   # a crashed Genesis leaves a marked folder; disk work only
        if (Path(self.settings.worlds_home) / wid).exists():
            raise ValueError(f"a world with the id '{wid}' already exists")
        return self._advance(lambda: self._reset(premise))

    def answer(self, text: str) -> Question | Sheet:
        if not text.strip():
            raise ValueError("the answer must not be empty")
        if self._pending is None:
            raise ValueError("there is no question to answer")

        def apply():
            self._log.append({"question": self._pending, "answer": text.strip()})
            self._asked += 1
            self._pending = None
        return self._advance(apply)

    def deny(self, changes: str, premise: Premise | None = None) -> Question | Sheet:
        """Send the sheet back. `premise` may change the description and the map, never the name."""
        if self.sheet is None:
            raise ValueError("there is no world sheet to deny")
        new = None
        if premise is not None:
            if premise.name.strip() != self.premise.name:
                raise ValueError("the world name cannot be changed")
            new = self._checked(premise)
            if new == self.premise:
                new = None
        if not changes.strip() and new is None:
            raise ValueError("the things to change must not be empty")

        def apply():
            if changes.strip():
                self._log.append({"change": changes.strip()})
            if new is not None:
                self.premise = new
            self._asked = 0
            self.sheet = None
        return self._advance(apply)

    def _reset(self, premise: Premise) -> None:
        self.premise, self.sheet, self._log, self._asked, self._pending = premise, None, [], 0, None

    def _advance(self, apply: Callable[[], None]) -> Question | Sheet:
        """Change the state, ask the next turn; a failed turn leaves the state as it was."""
        before = (self.premise, self.sheet, list(self._log), self._asked, self._pending)
        try:
            apply()
            return self._turn()
        except BaseException:
            self.premise, self.sheet, self._log, self._asked, self._pending = before
            raise

    def _qa(self) -> list[dict]:
        return [dict(e) for e in self._log if "question" in e]

    def _changes(self) -> list[str]:
        return [e["change"] for e in self._log if "change" in e]

    def _images(self) -> list[tuple[str, bytes]]:
        return [self.premise.image] if self.premise.image else []

    def _turn(self) -> Question | Sheet:
        limits, name = self.settings.limits, self.premise.name
        may_ask = self._asked < limits.genesis_questions
        premise = self.premise
        # The name is a label: the model never sees it, and the app puts it into the sheet.
        payload = {"description": premise.description, "qa": self._qa(),
                   "changes": self._changes(), "may_ask": may_ask}

        def check(data: dict) -> list[str]:
            q, sheet = data["question"], data["sheet"]
            if sheet is not None:
                sheet["name"] = name
            if (q is None) == (sheet is None):
                return ["give exactly one of 'question' and 'sheet'"]
            if sheet is not None:
                return [f"sheet: {m}" for m in check_sheet(sheet, name, limits)]
            if not may_ask:
                return ["question: no more questions may be asked; give the sheet"]
            return [] if q.strip() else ["question: must not be empty"]

        data = chron.ask(self.env, "genesis-turn", payload, _TURN_SCHEMA, check=check,
                         images=self._images(), guideline=chron.guideline(self.env))
        if data["sheet"] is not None:
            self._pending, self.sheet = None, Sheet(data["sheet"])
            return self.sheet
        self._pending = data["question"].strip()
        return Question(self._pending)

    # ---- file checks -----------------------------------------------------
    def _check_file(self, path: str, content: str) -> list[str]:
        sheet = self.sheet.data
        limits = self.settings.limits
        try:
            if path == "world.yaml":
                return validate_world_yaml(load_yaml(content), sheet)
            if path == "state.yaml":
                data = load_yaml(content)
                date = data.get("date") if isinstance(data, dict) else None
                if date != sheet["calendar"]["start_date"]:
                    return ["state.yaml: date must be the start date"]
                return []
            if path.startswith("observations/"):
                o = parse_observations(content)
                errors = [f"{path}: {m}" for m in validate_observations(o, limits)]
                start = sheet["calendar"]["start_date"]
                if o.date is not None and o.date != start:
                    errors.append(f"{path}: the header date must be the start date {start}, not {o.date}")
                return errors
            if path.startswith("canon/"):
                general = path == "canon/general.md"
                canon = parse_canon(content, general)
                return ([f"{path}: canon line is malformed: {raw.strip()!r}" for raw in canon.errors]
                        + [f"{path}: {m}" for m in check_caps(canon, general, limits)])
            if path.startswith("technology/"):
                return [f"{path}: {m}" for m in validate_tech(parse_tech(content), limits)]
            if owner_of(path) is not None:
                return validate_entity(parse_entity(content, path), path, limits)
        except EntityError as e:
            return [str(e)]
        except _YAML_ERRORS as e:
            return [f"{path}: cannot be read: {e}"]
        return [f"{path}: not a file Genesis writes"]

    def _check_files(self, files: list[dict], allowed: Callable[[str], bool]) -> tuple[list[str], set[str]]:
        errors: list[str] = []
        seen: set[str] = set()
        for f in files:
            path = f["path"]
            try:
                ok = normalize_path(path) == path
            except PathError:
                ok = False
            if not ok:
                errors.append(f"{path!r}: not a valid path relative to the world folder")
            elif path in seen:
                errors.append(f"{path}: written twice")
            elif not allowed(path):
                errors.append(f"{path}: not allowed here")
            else:
                errors += self._check_file(path, f["content"])
            seen.add(path)
        return errors, seen

    def _check_world_files(self, data: dict) -> list[str]:
        errors, seen = self._check_files(data["files"], lambda p: p in WORLD_PATHS)
        missing = [p for p in WORLD_PATHS if p not in seen]
        return errors + ([f"missing files: {', '.join(missing)}"] if missing else [])

    def _check_call(self, data: dict, allowed: list[str], required: list[str], role: str | None = None,
                    known: set[str] = frozenset()) -> list[str]:
        """The errors of one Genesis answer: `allowed` paths (and, for a domain call, the entity files of
        its own folder), every `required` path present, at most `genesis_entities` entity files, and every
        link pointing to an entity of `known` or of the answer itself."""
        files = data["files"]
        errors, seen = self._check_files(
            files, lambda p: p in allowed or (role is not None and owner_of(p) == role))
        missing = [p for p in required if p not in seen]
        errors += [f"missing files: {', '.join(missing)}"] if missing else []
        if role is None:
            return errors
        limit = self.settings.limits.genesis_entities
        mine = [f for f in files if owner_of(f["path"]) == role]
        if len(mine) > limit:
            errors.append(f"{len(mine)} entity files, at most {limit} are allowed")
        parsed = []
        for f in mine:
            try:
                parsed.append((f["path"], parse_entity(f["content"], f["path"])))
            except (EntityError, *_YAML_ERRORS):
                pass    # reported by the file check
        ids = set(known) | {e.id for _, e in parsed}
        for path, e in parsed:
            for i, link in enumerate(e.links):
                to = link.get("to") if isinstance(link, dict) else None
                if isinstance(to, str) and to and to not in ids:
                    errors.append(f"{path}: link {i} points to '{to}', which no earlier call and no file of "
                                  f"this answer wrote")
        return errors

    # ---- confirm ---------------------------------------------------------
    def confirm(self) -> str:
        if self.sheet is None:
            raise ValueError("there is no world sheet to confirm")
        wid = world_id(self.premise.name)
        home = Path(self.settings.worlds_home)
        main, agent = home / wid, home / AGENTS_DIR / wid
        try:
            clean_unfinished(self.settings)
        except OSError as e:
            raise GenesisFailed(f"Genesis failed: {e}") from e
        if main.exists():
            raise GenesisFailed(f"A world with the id '{wid}' already exists.")
        try:
            return self._build(wid, main, agent)
        except Stopped:
            self._remove(main, agent)
            raise
        except Exception as e:
            self._remove(main, agent)
            if isinstance(e, GenesisFailed):
                raise
            if isinstance(e, CallFailed):
                raise GenesisFailed(f"The Chronicler model's answer failed ({e.reason}): "
                                    f"{e.detail or 'no detail'}") from e
            raise GenesisFailed(f"Genesis failed: {e}") from e

    @staticmethod
    def _remove(*folders: Path) -> None:
        for folder in folders:
            try:
                if folder.exists():
                    remove_tree(folder)
            except OSError:
                pass    # the marker stays in the world folder; the next start cleans it up

    def _write(self, world: Path, files: list[dict]) -> None:
        for f in files:
            write_text(world / f["path"], _text(f["content"]))

    def _lint_failure(self, errors) -> GenesisFailed:
        return GenesisFailed("The world files still fail the checks after one correction:\n"
                             + "\n".join(f"- {e.message}" for e in errors))

    def _ask_files(self, kind: str, payload: dict, check, *, role: str | None = None,
                   images: list[tuple[str, bytes]] = ()) -> list[dict]:
        """One Genesis call: the Genesis token limit, and once more after a failed call."""
        limits = self.settings.limits
        def restored(data: dict) -> list[str]:
            for f in data["files"]:
                if f["path"] == "world.yaml":
                    f["content"] = self._with_name(f["content"])
            return check(data)

        for attempt in range(limits.call_retries + 1):
            try:
                return chron.ask(self.env, kind, payload, _FILES_SCHEMA, check=restored, images=images,
                                 role=role, max_tokens=limits.genesis_max_tokens)["files"]
            except CallFailed:
                if attempt == limits.call_retries:
                    raise
        raise AssertionError("unreachable")

    def _with_name(self, content: str) -> str:
        """`world.yaml` as the model wrote it, without a name, with the name of the premise put in."""
        return f"name: {json.dumps(self.premise.name, ensure_ascii=False)}\n" + self._shown("world.yaml", content)

    @staticmethod
    def _shown(path: str, content: str) -> str:
        """What a model is given of a file: `world.yaml` without its name line, which is only a label."""
        if path != "world.yaml":
            return content
        return "".join(l for l in content.splitlines(keepends=True) if not l.startswith("name:"))

    @staticmethod
    def _observations_of(path: str) -> str | None:
        """The observations file of the domain that owns a canon or entity file."""
        role = owner_of(path)
        if role is None and path.startswith("canon/") and path.endswith(".md"):
            stem = path[len("canon/"):-len(".md")]
            role = next((r for r in DOMAIN_ROLES if CANON_FILE[r] == stem), None)
        return path_of(role) if role else None

    @staticmethod
    def _is_world_path(path: str) -> bool:
        """A path named by a model is read only if it is a plain path inside the world folder."""
        try:
            return normalize_path(path) == path
        except PathError:
            return False

    def _fix(self, world: Path, errors: list[str], paths: list[str]) -> None:
        named = [p for p in dict.fromkeys(paths) if self._is_world_path(p)]
        # A figure moved out of a canon or entity file goes to the observations of its domain.
        named += [o for o in dict.fromkeys(self._observations_of(p) for p in named)
                  if o and o not in named and (world / o).is_file()]
        # A named file that does not exist (a violation may name one) is skipped; the fix may create it.
        current = [{"path": p, "content": self._shown(p, read_text(world / p))} for p in named
                   if (world / p).is_file()]
        files = self._ask_files("genesis-fix", {"errors": errors, "files": current},
                                lambda d: self._check_files(d["files"], lambda p: p in named)[0])
        self._write(world, files)

    @staticmethod
    def _problems(world: Path, limits) -> list:
        return lint_world(world, limits) + unresolved_ids(world)

    def _lint_and_fix(self, world: Path) -> None:
        limits = self.settings.limits
        errors = self._problems(world, limits)
        if not errors:
            return
        self._fix(world, [e.message for e in errors], [e.path for e in errors])
        errors = self._problems(world, limits)
        if errors:
            raise self._lint_failure(errors)

    def _domain_roles(self) -> list[str]:
        """The domains Genesis writes, in pipeline order; no Arcana call in a world without magic."""
        none = self.sheet.data["magic"] == "none"
        return [r for r in DOMAIN_ROLES if not (r == "arcana" and none)]

    def _build(self, wid: str, main: Path, agent: Path) -> str:
        s, sheet = self.settings, self.sheet.data
        start = sheet["calendar"]["start_date"]
        repo = Repo.init(main, agent, s.branch)
        repo.remote = s.remote
        (repo.local_dir / GENESIS_MARKER).write_text("", encoding="utf-8")
        world = main
        # The name is a label: no Genesis call is given it, in the premise, the sheet or world.yaml.
        premise = {"description": self.premise.description}
        base = {"premise": premise, "qa": self._qa(), "changes": self._changes(),
                "sheet": {k: v for k, v in sheet.items() if k != "name"}}

        world_files = self._ask_files("genesis-world", base, self._check_world_files, images=self._images())
        self._write(world, world_files)
        write_text(world / "world_notes.md", notes_lines(sheet["world_notes"]))
        save_inbox(world, Inbox())

        # What the later calls are given: world.yaml, the technology files, every canon and observations
        # file so far in full, and one row per entity so far.
        shared = [{"path": f["path"], "content": self._shown(f["path"], _text(f["content"]))}
                  for f in world_files if f["path"] != "state.yaml"]
        rows: list[dict] = []
        active = self._domain_roles()
        for role in DOMAIN_ROLES:
            canon = f"canon/{CANON_FILE[role]}.md" if CANON_FILE[role] else None
            if role not in active:
                write_text(world / canon, "")    # a world without magic holds an empty arcana canon
                continue
            required = ([canon] if canon else []) + [path_of(role)]
            files = self._ask_files(
                genesis_kind(role), {**base, "files": list(shared), "entities": list(rows)},
                lambda d, role=role, required=required: self._check_call(
                    d, required, required, role, {r["id"] for r in rows}), role=role)
            self._write(world, files)
            by_path = {f["path"]: f["content"] for f in files}
            shared += [{"path": p, "content": _text(by_path[p])} for p in required]
            for f in files:
                if owner_of(f["path"]) is not None:
                    e = parse_entity(f["content"], f["path"])
                    rows.append({"id": e.id, "name": e.name, "type": e.type, "folder": f["path"].split("/")[0],
                                 "region": e.region, "summary": e.summary})
        general = self._ask_files(
            genesis_kind("general-canon"), {**base, "files": list(shared), "entities": list(rows)},
            lambda d: self._check_call(d, [GENERAL_CANON], [GENERAL_CANON]))
        self._write(world, general)
        self._lint_and_fix(world)

        repo.commit_main(f"[{wid}] P1 {start} | genesis files")
        repo.setup_agent_folder()

        verdict, rec, state = self._audit(wid, repo, world, start)
        if verdict.violations:
            self._fix(world, [f"{v['file']}: {v['rule']}. The version that stands: {v['stands']}. "
                              f"Fix: {v['fix']}" for v in verdict.violations],
                      [v["file"] for v in verdict.violations])
            errors = self._problems(world, s.limits)
            if errors:
                raise self._lint_failure(errors)

        self._write_record(world, start)
        index = build_index(world)
        write_index(world, index)
        front = {"prompts": [1], "tick": None, "title": self.premise.name, "facts_used": []}
        write_text(world / "chronicle" / f"P-0001-{start}.md",
                   "---\n" + dump_yaml(front) + "---\n" + sheet["prolog"].rstrip("\n") + "\n")
        d = parse_date(start)
        record = PassRecord(
            tick=int(state.counters["tick"]), period=Period(d, d), open_threads="", digest="",
            calls=[rec], name="ticks/P-0001-genesis.md", verdict=asdict(verdict),
            chronicler=[{k: e[k] for k in ("call", "started", "seconds", "usage")}
                        for e in self.call_log if e.get("kind") == "chronicler"])
        write_record(world, record)

        write_text(repo.local_dir / GENESIS_DEBUG, json.dumps(self.call_log, ensure_ascii=False) + "\n")
        repo.commit_main(f"[{wid}] P1 {start} | genesis")
        repo.tag_prompt(1)
        repo.push_prompt(1)
        (repo.local_dir / GENESIS_MARKER).unlink()
        return wid

    def _audit(self, wid: str, repo: Repo, world: Path, start: str):
        cfg = world_config(self.settings, wid)
        d = parse_date(start)
        index = build_index(world)
        state = load_state(world)
        cal = Calendar.from_world(load_yaml(read_text(world / "world.yaml")))
        ctx = CallContext(cfg=cfg, repo=repo, client=self.client, cal=cal, tick=int(state.counters["tick"]),
                          period=Period(d, d), index=index, inbox=Inbox(), state=state, pass_id="P1",
                          progress=self.progress, stop=self.stop.is_set, call_log=self.call_log)
        records = [{"id": r.id, "name": r.name, "type": r.type, "owner": r.owner, "status": r.status,
                    "region": r.region, "summary": r.summary, "links": r.links, "ongoing": r.ongoing,
                    "as_of": r.as_of} for r in sorted(index.active.values(), key=lambda r: r.id)]
        packet = {"pass": "P1", "period": None, "mandatory": [], "calls": [], "pending": [],
                  "imagined": list(self.sheet.data.get("imagined") or []),
                  "index": {"records": records, "tombstones": []}, "findings": {}, "genesis": True}
        brief = build_continuity_brief("audit", world_notes=read_text(world / "world_notes.md"),
                                       packet=packet)
        verdict, rec = run_continuity_call(ctx, brief, "audit", changed_domains=list(DOMAIN_ROLES),
                                           roles_in_pass=list(DOMAIN_ROLES), mandatory_ids=set())
        return verdict, rec, state

    def _write_record(self, world: Path, start: str) -> None:
        p = self.premise
        write_text(world / "genesis" / "premise.md", _text(f"# {p.name}\n\n{p.description}\n"))
        if p.image is not None:
            media, data = p.image
            target = world / "genesis" / f"map.{IMAGE_EXT[media]}"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        lines = ["# Questions and changes\n"]
        n = c = 0
        for e in self._log:
            if "question" in e:
                n += 1
                lines.append(f"\n## Question {n}\n\n{e['question']}\n\nAnswer: {e['answer']}\n")
            else:
                c += 1
                lines.append(f"\n## Things to change {c}\n\n{e['change']}\n")
        write_text(world / "genesis" / "questions.md", _text("".join(lines)))
        write_text(world / "genesis" / "sheet.yaml", dump_yaml(self.sheet.data))
