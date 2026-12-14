"""The headless world session: the only thing the desktop UI talks to (v10 §17.3, §17.4, §17.7).

Every action runs on the calling (worker) thread. The session keeps the world's lock from `open`
to `close`, the message log and the data of the status line."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field, replace

from . import narrate
from .actions import Declined, InputRejected, check_span, run_intervene, run_observe, span_words
from .blocks import Choice, ChoiceBlock, choice_error, inquiry_block
from .calendar import Span, parse_date
from .config import Settings, world_config
from .decree import Answer
from .explore import run_explore
from .gitops import GitError, LockError, Repo
from .index import build_index
from .messages import Message, MessageLog, Part
from .runner import CallFailed
from .state import load_state
from .step import Refused, StepError, StepResult, answer_inquiry
from .tick import App, _world_yaml
from .worlds import read_genesis_debug


class SessionError(Exception):
    pass


@dataclass
class Status:
    line: str
    ongoing: list[str] = field(default_factory=list)
    paused: bool = False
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
        repo = Repo(cfg.repo, cfg.agent, cfg.branch, cfg.remote)
        repo.setup_agent_folder()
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
            narrate.wire(app)
            name = str(_world_yaml(app.main_world).get("name") or world_id)
            log = MessageLog(repo.local_dir / "messages.jsonl")
            log.prune(repo.live_prompts())
            log.abandon_running()
            if not log.items:
                m = log.add("genesis", name, None)
                m.prompts = [1]
                m.parts.append(Part("narrative", 1, narrate.chronicle_text(app.main_world, 1) or ""))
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

    def set_tone(self, tone: str, note: str = "") -> None:
        """The tone for the calls from now on."""
        self.app.cfg = replace(self.app.cfg, tone=tone, tone_note=note)

    def stop(self) -> None:
        self.app.stop.set()

    def check_span(self, span: Span) -> str | None:
        return check_span(self.app, span)

    # ---- status ------------------------------------------------------------
    def status(self) -> Status:
        if self._busy and self._status is not None:   # the worker is writing the files
            return Status(self._status.line, self._status.ongoing, self._status.paused,
                          self._status.can_undo, True)
        state = load_state(self.app.main_world)
        names = {i: r.name for i, r in build_index(self.app.main_world).active.items()}
        ongoing = [f"{names.get(o['entity'], o['entity'])}: {o['what']}" for o in state.ongoing_shown]
        self._status = Status(status_line(self.name, state.date, state.last_span), ongoing,
                              bool(state.paused), len(self.app.repo.live_prompts()) >= 2, self._busy)
        return self._status

    # ---- messages ------------------------------------------------------------
    def _changed(self, m: Message) -> None:
        self.messages.save()
        self.app.progress({"kind": "message", "id": m.id})

    @contextmanager
    def _action(self, kind: str, text: str):
        live = self.app.repo.live_prompts()
        m = self.messages.add(kind, text, live[-1] if live else None)
        with self._working(m):
            self._changed(m)
            yield m

    @contextmanager
    def _working(self, m: Message):
        """The busy state of an action: a fresh status cache, the message's debug list as the call log."""
        self.status()
        old = self.app.call_log
        self.app.call_log = m.debug
        self._busy = True
        try:
            yield
        finally:
            self._busy = False
            self.app.call_log = old

    def _fail(self, m: Message, reason: str) -> None:
        m.parts.append(Part("error", None, reason))
        m.state = "failed"
        self._changed(m)

    def _show_result(self, m: Message, result: StepResult, note: str | None = None) -> None:
        prompt = result.prompt
        m.prompts.append(prompt)
        if note:
            m.parts.append(Part("note", prompt, note))
        if result.paused is not None:
            block = inquiry_block(self.app, result.paused)
            m.parts.append(Part("block", prompt, block=block.to_dict()))
            m.state = "paused"
        else:
            text = narrate.chronicle_text(self.app.main_world, prompt)
            if text is not None:
                m.parts.append(Part("narrative", prompt, text))
            m.state = "done"
        self._changed(m)

    # ---- actions ---------------------------------------------------------------
    @contextmanager
    def _span_in_text(self, m: Message, make_text: Callable[[str], str]):
        """While the action runs, the chosen span replaces "the Chronicler decides" in the message text."""
        progress = self.app.progress

        def chosen(event: dict) -> None:
            if event.get("kind") == "span":
                m.text = make_text(span_words(Span(event["years"], event["months"], event["days"])))
                self._changed(m)
            progress(event)

        self.app.progress = chosen
        try:
            yield
        finally:
            self.app.progress = progress

    def observe(self, span: Span | None) -> Message:
        text = f"Observe: {span_words(span)}" if span is not None else "Observe: the Chronicler decides"
        with self._action("observe", text) as m, self._span_in_text(m, lambda words: f"Observe: {words}"):
            try:
                out = run_observe(self.app, span)
                self._show_result(m, out.result)
            except (CallFailed, StepError) as e:
                self._fail(m, str(e))
            return m

    def intervene(self, text: str, span: Span | None,
                  ask: Callable[[ChoiceBlock], Choice]) -> Message | Rejected:
        words = span_words(span) if span is not None else "the Chronicler decides"
        with self._action("intervene", f"Intervene: {words}") as m, \
                self._span_in_text(m, lambda chosen: f"Intervene: {chosen}"):
            pairs: list[tuple[ChoiceBlock, Part]] = []   # keeps the blocks alive, compared with `is`

            def asking(block: ChoiceBlock) -> Choice:
                part = next((p for b, p in pairs if b is block), None)
                if part is None:
                    part = Part("block", None, block=block.to_dict())
                    pairs.append((block, part))
                    m.parts.append(part)
                part.block, part.chosen = block.to_dict(), None
                self._changed(m)
                choice = ask(block)
                part.chosen = {"option": choice.option, "text": choice.text, "prompt": None}
                self._changed(m)
                return choice

            try:
                out = run_intervene(self.app, text, span, asking)
            except InputRejected as e:
                self.messages.remove(m)
                self.app.progress({"kind": "message", "id": m.id})
                return Rejected(e.message, text)
            except Declined as e:
                self._fail(m, e.message)
                return m
            except (CallFailed, StepError) as e:
                self._fail(m, str(e))
                return m
            for _, part in pairs:
                part.prompt = out.result.prompt
                if part.chosen is not None:
                    part.chosen["prompt"] = out.result.prompt
            self._show_result(m, out.result, out.note_summary)
            return m

    def explore(self, text: str, ask_question: Callable[[str], str]) -> Message:
        with self._action("explore", text) as m:
            def asking(question: str) -> str:
                part = Part("question", None, question)
                m.parts.append(part)
                self._changed(m)
                part.reply = ask_question(question)
                self._changed(m)
                return part.reply

            try:
                out = run_explore(self.app, text, asking)
            except (CallFailed, StepError) as e:
                self._fail(m, str(e))
                return m
            if out.prompt is not None:
                m.prompts.append(out.prompt)
            m.parts.append(Part("text", out.prompt, out.answer))
            m.state = "done"
            self._changed(m)
            return m

    def answer_inquiry(self, choice: Choice) -> Message:
        m = next((x for x in reversed(self.messages.items) if x.state == "paused"), None)
        part = next((p for p in reversed(m.parts) if p.type == "block" and p.chosen is None
                     and (p.block or {}).get("kind") == "inquiry"), None) if m else None
        if m is None or m.state != "paused" or part is None:
            raise SessionError("no step is paused")
        if error := choice_error(choice):
            part.block["error"] = error
            self._changed(m)
            return m
        answer = Answer("veto" if choice.option == 4 else "define", choice.text)
        with self._working(m):
            try:
                result = answer_inquiry(self.app, answer)
                if isinstance(result, Refused):
                    part.block["error"] = result.notes
                    self._changed(m)
                    return m
                part.block["error"] = ""
                part.chosen = {"option": choice.option, "text": choice.text, "prompt": result.prompt}
                self._show_result(m, result)
            except (CallFailed, StepError) as e:   # the repo is back at the pause: answer again
                part.block["error"] = str(e)
                self._changed(m)
            finally:
                self.app.progress({"kind": "phase", "phase": "normal"})
        return m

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
        date = load_state(self.app.main_world).date
        if undone is None:
            what = f"step {res.number}"
        elif undone.prompts and undone.prompts[0] != res.number:   # only the answer was undone
            what = "the answer to the Inquiry"
        else:
            what = undone.text
        return UndoNotice(f"Undone: {what}. The world is back at {date}")
