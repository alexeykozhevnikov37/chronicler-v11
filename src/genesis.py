"""Genesis (§8.8): the sheet turns, then the repository, its one world call and the first prompt."""
from __future__ import annotations

import json
import threading
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, replace
from pathlib import Path

from . import chron, chronicle, history, knowledge
from .calendar import parse_date
from .call import run_world_call
from .chron import ChronEnv
from .config import Settings, world_config
from .engine import App
from .gitops import GitError, Repo
from .inputs import NOTES, call_input
from .lint import lint_tree
from .runner import CallFailed, Stopped
from .schemas import _STR, _obj
from .state import State, save_state
from .step import FAILURES, check_headline
from .textio import dump_yaml, read_text, write_text
from .tools import WorldTools
from .world import SHEET_SCHEMA, check_sheet, notes_lines, world_yaml
from .worlds import GENESIS_DEBUG, GENESIS_MARKER, clean_unfinished, remove_tree, world_id

IMAGE_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}

_TURN_SCHEMA = _obj(question={"anyOf": [_STR, {"type": "null"}]},
                    sheet={"anyOf": [SHEET_SCHEMA, {"type": "null"}]})
_WORLD_SCHEMA = _obj(headline=_STR)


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
    """`\n` line ends and a newline at the end."""
    text = content.replace("\r\n", "\n").replace("\r", "\n")
    return text if text.endswith("\n") else text + "\n"


class GenesisFlow:
    def __init__(self, settings: Settings, client, progress: Callable[[dict], None],
                 stop: threading.Event):
        self.settings = settings
        self.client = client
        self.progress = progress
        self.stop = stop
        self.call_log: list[dict] = []
        self.premise: Premise | None = None
        self.sheet: Sheet | None = None
        self.warning = ""   # the world is created, but something is left for the user to do
        self._log: list[dict] = []      # {"question", "answer"} and {"change"} entries, in order
        self._asked = 0                 # questions answered in the current round
        self._denied: list[dict] = []   # {"sheet", "changes"} of each sheet sent back, oldest first
        self._pending: str | None = None

    def set_units(self, units: str) -> None:
        """The measuring system for the calls from now on."""
        self.settings = replace(self.settings, units=units)

    def set_register(self, value: int) -> None:
        """The register for the calls from now on."""
        self.settings = replace(self.settings, register=value)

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
        wid = world_id(premise.name)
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
            self._denied.append({"sheet": self.sheet.data, "changes": changes.strip()})
            if changes.strip():
                self._log.append({"change": changes.strip()})
            if new is not None:
                self.premise = new
            self._asked = 0
            self.sheet = None
        return self._advance(apply)

    def _reset(self, premise: Premise) -> None:
        self.premise, self.sheet, self._log, self._asked, self._pending = premise, None, [], 0, None
        self._denied = []

    def _advance(self, apply: Callable[[], None]) -> Question | Sheet:
        """Change the state, ask the next turn; a failed turn leaves the state as it was."""
        before = (self.premise, self.sheet, list(self._log), self._asked, self._pending, list(self._denied))
        try:
            apply()
            return self._turn()
        except BaseException:
            self.premise, self.sheet, self._log, self._asked, self._pending, self._denied = before
            raise

    def _questions(self) -> list[dict]:
        return [dict(e) for e in self._log if "question" in e]

    def _changes(self) -> list[str]:
        return [e["change"] for e in self._log if "change" in e]

    def _images(self) -> list[tuple[str, bytes]]:
        return [self.premise.image] if self.premise.image else []

    def _turn(self) -> Question | Sheet:
        s = self.settings
        left = s.limits.genesis_questions - self._asked
        # The name is a label: the model never sees it.
        payload = {"description": self.premise.description, "questions": self._questions(),
                   "changes": self._denied, "questions_left": left, "register": s.register}

        def check(data: dict) -> list[str]:
            question, sheet = data["question"], data["sheet"]
            if (question is None) == (sheet is None):
                return ["give exactly one of 'question' and 'sheet'"]
            if sheet is not None:
                return [f"sheet: {m}" for m in check_sheet(sheet, s.limits)]
            if left <= 0:
                return ["question: no more questions may be asked; give the sheet"]
            return [] if question.strip() else ["question: must not be empty"]

        env = ChronEnv(self.client, s.models, s.effort, s.prompts_dir, s.limits, self.progress, self.stop.is_set,
                       self.call_log, s.units)
        data = chron.ask(env, "genesis-sheet", payload, _TURN_SCHEMA, check=check, images=self._images())
        if data["sheet"] is not None:
            self._pending, self.sheet = None, Sheet(data["sheet"])
            return self.sheet
        self._pending = data["question"].strip()
        return Question(self._pending)

    # ---- confirm ---------------------------------------------------------
    def confirm(self) -> str:
        """Create the world of the confirmed sheet and return its id. When it fails or is stopped, nothing of
        the world is left and the flow still holds the sheet."""
        if self.sheet is None:
            raise ValueError("there is no world sheet to confirm")
        self.warning = ""
        wid = world_id(self.premise.name)
        folder = Path(self.settings.worlds_home) / wid
        try:
            clean_unfinished(self.settings)
        except OSError as e:
            raise GenesisFailed(f"The world could not be created: {e}") from e
        if folder.exists():
            raise GenesisFailed("A world with this name already exists.")
        try:
            repo = self._build(wid, folder)
        except Stopped:
            self._remove(folder)
            raise
        except CallFailed as e:
            self._remove(folder)
            raise GenesisFailed(FAILURES[e.reason].format(detail=e.detail)) from e
        except Exception as e:
            self._remove(folder)
            raise GenesisFailed(f"The world could not be created: {e}") from e
        except BaseException:
            self._remove(folder)
            raise
        try:
            repo.push_prompt(1)
        except GitError as e:
            self.warning = (f"The world is saved, but it could not be pushed to the remote: {e} "
                            "Push it with git before the next action.")
        return wid

    @staticmethod
    def _remove(folder: Path) -> None:
        # a folder that cannot be removed keeps its marker; the next start cleans it up
        with suppress(OSError):
            if folder.exists():
                remove_tree(folder)

    def _build(self, wid: str, folder: Path) -> Repo:
        """The repository of the world, committed and tagged as P-0001."""
        sheet = self.sheet.data
        start = sheet["calendar"]["start_date"]
        repo = Repo.init(folder, self.settings.branch)
        repo.remote = self.settings.remote
        marker = repo.local_dir / GENESIS_MARKER
        marker.write_text("", encoding="utf-8")
        self._write_sheet_files(folder)
        repo.commit_main("genesis: world sheet")
        headline = self._world_call(wid, repo)
        chronicle.write_entry(folder, 1, start, start, headline, sheet["prolog"])
        repo.commit_main(f"[{wid}] P-0001 {start} | {headline}")
        repo.tag_prompt(1)
        with suppress(OSError):   # without it the Debug view only has nothing to show for Genesis
            write_text(repo.local_dir / GENESIS_DEBUG, json.dumps(self.call_log, ensure_ascii=False) + "\n")
        marker.unlink()   # from here on the world is kept
        return repo

    def _write_sheet_files(self, world: Path) -> None:
        """What code writes from the premise and the sheet: the first commit."""
        premise, sheet = self.premise, self.sheet.data
        write_text(world / "world.yaml", dump_yaml(world_yaml(sheet, premise.name)))
        write_text(world / NOTES, notes_lines(sheet["world_notes"]))
        save_state(world, State(sheet["calendar"]["start_date"]))
        write_text(world / history.PATH, "")
        write_text(world / knowledge.BOUNDARIES, knowledge.EMPTY_BOUNDARIES)
        record = world / "genesis"
        write_text(record / "premise.md", _text(f"# {premise.name}\n\n{premise.description}"))
        if premise.image is not None:
            media, data = premise.image
            (record / f"map.{IMAGE_EXT[media]}").write_bytes(data)
        lines = ["# Questions and changes\n"]
        questions = changes = 0
        for e in self._log:
            if "question" in e:
                questions += 1
                lines.append(f"\n## Question {questions}\n\n{e['question']}\n\nAnswer: {e['answer']}\n")
            else:
                changes += 1
                lines.append(f"\n## Things to change {changes}\n\n{e['change']}\n")
        write_text(record / "questions.md", _text("".join(lines)))
        write_text(record / "sheet.yaml", dump_yaml(sheet))

    def _world_call(self, wid: str, repo: Repo) -> str:
        """The call that writes the world into the tree, and its headline."""
        app = App(world_config(self.settings, wid), repo, self.client, self.progress, self.stop, self.call_log)
        world, limits, cal = app.world, app.limits, app.calendar
        sheet = self.sheet.data
        start = sheet["calendar"]["start_date"]
        base = repo.head()
        notes_text = read_text(world / NOTES)
        genesis = {"description": self.premise.description, "questions": self._questions(),
                   "changes": self._changes(), "sheet": sheet}

        def make_tools(settled: dict) -> WorldTools:
            return WorldTools(world, "genesis-world", limits, cal, parse_date(start), 1,
                              known_world=sheet["known_world"], settled=settled)

        def make_input(settled: dict) -> str:
            return call_input("genesis-world", world, limits, date=start, register=app.cfg.register,
                              genesis=genesis)

        def lint(answer: dict, tools: WorldTools) -> list[str]:
            return lint_tree(world, repo, base, limits, cal, current_date=start, today=start, notes_text=notes_text)

        answer, _ = run_world_call(app, "genesis-world", make_tools=make_tools, make_input=make_input,
                                   schema=_WORLD_SCHEMA, check=lambda a: check_headline(a["headline"], limits),
                                   lint=lint, reset=lambda: repo.reset_main(base), images=self._images())
        return answer["headline"]
