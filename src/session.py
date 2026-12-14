"""The headless world session: the only thing the desktop UI talks to (§8.1, §8.7, §13.4, §13.7).

Every action runs on the calling (worker) thread. The session keeps the world's lock from `open`
to `close`, the message log and the data of the status line."""
from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace

from . import chronicle, current
from .actions import Declined, InputRejected, check_span, run_intervene, run_observe, span_words
from .blocks import Choice, ChoiceBlock, choice_error
from .calendar import Span, parse_date
from .config import Settings, world_config
from .engine import App
from .explore import run_explore
from .gitops import GitError, LockError, Repo
from .logs import LOGGER
from .messages import Message, MessageLog, Part
from .runner import CallFailed, Stopped
from .state import load_state
from .step import FAILURES, StepError, StepResult
from .textio import load_yaml, read_text
from .worlds import read_genesis_debug

_logger = logging.getLogger(LOGGER)
_EMPTY_QUESTION = "Write a question."


class SessionError(Exception):
    pass


@dataclass
class Status:
    line: str
    ongoing: list[str] = field(default_factory=list)
    can_undo: bool = False
    busy: bool = False


@dataclass
class Rejected:
    error: str
    text: str


@dataclass
class UndoNotice:
    text: str


def status_line(name: str, date: str, last_span: dict | None) -> str:
    d = parse_date(date)
    span = last_span or {}
    line = f"{name} Year {d.year}"
    if span.get("months") or span.get("days"):
        line += f" Month {d.month}"
    if span.get("days"):
        line += f" Day {d.day}"
    return line


def _reason(error: Exception) -> str:
    """Why an action failed, for the user."""
    if isinstance(error, CallFailed):
        return FAILURES[error.reason].format(detail=error.detail)
    if isinstance(error, (Declined, StepError)):
        return str(error)
    return f"The action failed: {type(error).__name__}: {error}"


class WorldSession:
    def __init__(self, app: App, stack: ExitStack, messages: MessageLog, name: str):
        self.app = app
        self.name = name
        self.messages = messages
        self._stack = stack
        self._busy = False
        self._status: Status | None = None

    # ---- opening and closing ---------------------------------------------
    @classmethod
    def open(cls, settings: Settings, world_id: str, client, progress) -> "WorldSession":
        cfg = world_config(settings, world_id)
        repo = Repo(cfg.repo, cfg.branch, cfg.remote)
        stack = ExitStack()
        try:
            try:
                stack.enter_context(repo.lock())
            except LockError as e:
                raise SessionError(str(e)) from e
            g = repo.guard()
            if not g.ok:
                raise SessionError(g.blocked or "the world cannot be opened")
            app = App(cfg, repo, client, progress=progress)
            name = str(load_yaml(read_text(app.world / "world.yaml")).get("name") or world_id)
            log = MessageLog(repo.local_dir / "messages.jsonl")
            log.prune(repo.live_prompts())
            log.abandon_running()
            if not log.items:
                m = log.add("genesis", name, None)
                m.prompts = [1]
                m.parts.append(Part("narrative", 1, chronicle.narrative_of(app.world, 1) or ""))
                m.state = "done"
                m.debug = read_genesis_debug(repo.local_dir)
                log.save()
        except BaseException:
            stack.close()
            raise
        return cls(app, stack, log, name)

    def close(self) -> None:
        self._stack.close()

    def set_units(self, units: str) -> None:
        """The measuring system for the calls from now on."""
        self.app.cfg = replace(self.app.cfg, units=units)

    def set_register(self, value: int) -> None:
        """The register for the calls from now on."""
        self.app.cfg = replace(self.app.cfg, register=value)

    def stop(self) -> None:
        self.app.stop.set()

    def check_span(self, span: Span) -> str | None:
        return check_span(self.app.limits, span, self.app.calendar, parse_date(load_state(self.app.world).date))

    # ---- status ------------------------------------------------------------
    def status(self) -> Status:
        if self._busy and self._status is not None:   # the worker is writing the files
            return replace(self._status, busy=True)
        state = load_state(self.app.world)
        rows = current.ongoing(read_text(self.app.world / current.PATH))[:self.app.limits.ongoing_shown]
        self._status = Status(status_line(self.name, state.date, state.last_span),
                              [f"{subject}: {what}" for subject, what in rows],
                              len(self.app.repo.live_prompts()) >= 2, self._busy)
        return self._status

    # ---- messages ------------------------------------------------------------
    def _changed(self, m: Message) -> None:
        self.messages.save()
        self.app.progress({"kind": "message", "id": m.id})

    def _fail(self, m: Message, reason: str) -> None:
        m.parts.append(Part("error", None, reason))
        m.state = "failed"
        self._changed(m)

    def _finish(self, m: Message, prompt: int | None, parts: list[Part], warning: str) -> None:
        """The response of an action that succeeded; `prompt` is None when nothing was committed."""
        if prompt is not None:
            m.prompts.append(prompt)
        m.parts.extend(parts)
        if warning:
            m.parts.append(Part("error", prompt, warning))
        m.state = "done"
        self._changed(m)

    def _act(self, kind: str, text: str, body: Callable[[Message], None]) -> Message:
        """One action: its message, the guard and the body. An error of either fails the message; a stopped
        action leaves it running, to be marked abandoned at the next open."""
        live = self.app.repo.live_prompts()
        self.status()   # while the worker writes the files, status() answers from here
        m = self.messages.add(kind, text, live[-1] if live else None)
        old_log, self.app.call_log = self.app.call_log, m.debug
        self._busy = True
        try:
            self._changed(m)
            g = self.app.repo.guard()
            if g.ok:
                body(m)
            else:
                self._fail(m, g.blocked or "the world cannot be changed")
        except Stopped:
            raise
        except Exception as e:
            if not isinstance(e, Declined):
                _logger.error("%s failed", kind, exc_info=e)
            self._fail(m, _reason(e))
        finally:
            self._busy = False
            self.app.call_log = old_log
        return m

    # ---- actions ---------------------------------------------------------------
    def _asking(self, m: Message, ask: Callable[[ChoiceBlock], Choice]) -> Callable[[ChoiceBlock], Choice]:
        """`ask`, with the block and the choice recorded; an invalid choice asks the block again."""
        def asking(block: ChoiceBlock) -> Choice:
            part = Part("block", block=block.to_dict())
            m.parts.append(part)
            self._changed(m)
            while True:
                choice = ask(block)
                error = choice_error(choice)
                block = replace(block, error=error or "")
                part.block = block.to_dict()
                if not error:
                    break
                self._changed(m)
            part.chosen = {"option": choice.option, "text": choice.text}
            self._changed(m)
            return choice

        return asking

    @contextmanager
    def _span_in_text(self, m: Message, verb: str):
        """While the action runs, the chosen span replaces "the Chronicler decides" in the message text."""
        progress = self.app.progress

        def chosen(event: dict) -> None:
            if event.get("kind") == "span":
                m.text = f"{verb}: {span_words(Span(event['years'], event['months'], event['days']))}"
                self._changed(m)
            progress(event)

        self.app.progress = chosen
        try:
            yield
        finally:
            self.app.progress = progress

    def _show_step(self, m: Message, result: StepResult) -> None:
        parts = [Part("note", result.prompt, line) for line in result.notes]
        parts.append(Part("narrative", result.prompt, result.narrative))
        self._finish(m, result.prompt, parts, result.warning)

    def observe(self, span: Span | None, ask: Callable[[ChoiceBlock], Choice]) -> Message:
        words = span_words(span) if span is not None else "the Chronicler decides"

        def body(m: Message) -> None:
            with self._span_in_text(m, "Observe"):
                self._show_step(m, run_observe(self.app, span, self._asking(m, ask)))

        return self._act("observe", f"Observe: {words}", body)

    def intervene(self, text: str, span: Span | None,
                  ask: Callable[[ChoiceBlock], Choice]) -> Message | Rejected:
        words = span_words(span) if span is not None else "the Chronicler decides"
        rejected: list[Rejected] = []

        def body(m: Message) -> None:
            try:
                with self._span_in_text(m, "Intervene"):
                    result = run_intervene(self.app, text, span, self._asking(m, ask))
            except InputRejected as e:
                self.messages.remove(m)
                self.app.progress({"kind": "message", "id": m.id})
                rejected.append(Rejected(e.message, text))
                return
            self._show_step(m, result)

        m = self._act("intervene", f"Intervene: {words}", body)
        return rejected[0] if rejected else m

    def explore(self, text: str, ask_question: Callable[[str], str]) -> Message:
        if not text.strip():
            raise SessionError(_EMPTY_QUESTION)

        def body(m: Message) -> None:
            def asking(question: str) -> str:
                part = Part("question", None, question)
                m.parts.append(part)
                self._changed(m)
                part.reply = ask_question(question)
                self._changed(m)
                return part.reply

            out = run_explore(self.app, text, asking)
            self._finish(m, out.prompt, [Part("text", out.prompt, out.text())], out.warning)

        return self._act("explore", text, body)

    def undo(self) -> UndoNotice:
        if self._busy:
            raise SessionError("An action is running.")
        repo = self.app.repo
        with repo.lock():
            g = repo.guard()
            if not g.ok:
                raise SessionError(g.blocked or "the world cannot be rewound")
            live = repo.live_prompts()
            if len(live) < 2:
                raise SessionError("Only Genesis is left; there is nothing to undo.")
            undone = next((m for m in self.messages.items if live[-1] in m.prompts), None)
            try:
                res = repo.rewind()
            except GitError as e:
                raise SessionError(str(e)) from e
            self.messages.prune(repo.live_prompts())
        date = load_state(self.app.world).date
        what = f"step {res.number}" if undone is None else undone.text
        return UndoNotice(f"Undone: {what}. The world is back at {date}")
