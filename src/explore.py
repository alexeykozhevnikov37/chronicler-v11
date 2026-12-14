"""The Explore action: a question answered by one or two domain agents (spec §10.6)."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import chron
from .calendar import Calendar
from .call import TickFailed
from .gitops import Repo
from .roles import DOMAIN_ROLES
from .state import load_state
from .step import StepError
from .tick import App, _world_yaml, run_detail

_STR = {"type": "string"}
PATHS = ("clarify", "unclear", "boundary", "future", "ask")
COULD_NOT_ANSWER = "The question could not be answered."
_ROUTE_SCHEMA = {
    "type": "object", "required": ["path", "question", "owners", "answer"],
    "additionalProperties": False,
    "properties": {"path": {"type": "string", "enum": list(PATHS)}, "question": _STR,
                   "owners": {"type": "array", "items": _STR}, "answer": _STR}}
_ANSWER_SCHEMA = {"type": "object", "required": ["answer"], "additionalProperties": False,
                  "properties": {"answer": _STR}}


@dataclass
class Route:
    path: str
    question: str
    owners: list[str]
    answer: str


@dataclass
class ExploreOutcome:
    answer: str
    prompt: int | None
    gave_up: bool
    question: str | None = None


def route(app: App, text: str, reply: str | None = None) -> Route:
    world, limits = app.main_world, app.cfg.limits
    paused = bool(load_state(world).paused)
    magic_none = str(_world_yaml(world).get("magic")) == "none"

    def check(data: dict) -> list[str]:
        path, errors = data["path"], []
        if path == "clarify":
            if reply is not None:
                errors.append("path clarify is not allowed after the user's reply; choose another path")
            if not data["question"].strip():
                errors.append("path clarify needs a question")
        elif path == "unclear":
            if reply is None:
                errors.append("path unclear is allowed only after the user's reply")
            if not data["answer"].strip():
                errors.append("path unclear needs an answer: the one-line explanation")
        elif path == "ask":
            owners = data["owners"]
            ordered = [r for r in DOMAIN_ROLES if r in owners]
            if not 1 <= len(owners) <= limits.explore_agents:
                errors.append(f"path ask needs 1 to {limits.explore_agents} owners")
            elif ordered != owners:
                errors.append("owners must be domain roles in pipeline order, without repeats")
            elif magic_none and "arcana" in owners:
                errors.append("arcana is not an owner in a world without magic")
        elif path in ("boundary", "future") and not data["answer"].strip():
            errors.append(f"path {path} needs an answer")
        return errors

    data = chron.ask(app.env, "explore_route",
                     {"context": chron.context(world), "text": text, "clarification": reply,
                      "paused": paused}, _ROUTE_SCHEMA, check=check)
    return Route(data["path"], data["question"], list(data["owners"]), data["answer"])


def added_text(repo: Repo, base: str, paths: list[str]) -> list[dict]:
    """For each path, the lines of the file now that the file at `base` did not have."""
    out = []
    for path in paths:
        before = set((repo.show(base, path) or "").splitlines())
        now = repo.show("HEAD", path) or ""
        added = [line for line in now.splitlines() if line.strip() and line not in before]
        if added:
            out.append({"path": path, "added": "\n".join(added)})
    return out


def _reply(app: App, text: str, reply: str | None, answers: list[dict],
           newly: list[dict]) -> str:
    world = app.main_world
    state = load_state(world)
    payload = {"context": chron.context(world), "text": text, "clarification": reply,
               "today": state.date, "answers": answers, "newly_established": newly,
               "paused": bool(state.paused)}
    return chron.ask(app.env, "explore_answer", payload, _ANSWER_SCHEMA,
                     guideline=chron.guideline(app.env))["answer"]


def _ask(app: App, text: str, owners: list[str], reply: str | None) -> ExploreOutcome:
    repo = app.repo
    cal = Calendar.from_world(_world_yaml(app.main_world))
    prompt, base = repo.next_prompt(), repo.head()
    try:
        answers, rec = run_detail(app, cal, prompt, owners, text,
                                  read_only=bool(load_state(app.main_world).paused))
    except TickFailed:
        repo.reset_main(base)
        return ExploreOutcome(COULD_NOT_ANSWER, None, False)
    except BaseException:   # Stopped or any other failure leaves nothing committed
        repo.reset_main(base)
        raise
    if rec is None:
        repo.reset_main(base)
        return ExploreOutcome(_reply(app, text, reply, answers, []), None, False)
    repo.tag_prompt(prompt)
    repo.push_prompt(prompt)
    paths = list(dict.fromkeys(p for c in rec.calls for p in c.merged))
    return ExploreOutcome(_reply(app, text, reply, answers, added_text(repo, base, paths)), prompt, False)


def run_explore(app: App, text: str, ask_question: Callable[[str], str]) -> ExploreOutcome:
    if not text.strip():
        raise StepError("Write a question.")
    with app.repo.lock():
        g = app.repo.guard()
        if not g.ok:
            raise StepError(g.blocked)
        picked, asked, reply = route(app, text), None, None
        if picked.path == "clarify":
            asked = picked.question
            reply = ask_question(asked)
            picked = route(app, text, reply)
            if picked.path == "unclear":
                return ExploreOutcome(picked.answer, None, True, asked)
        if picked.path in ("boundary", "future"):
            return ExploreOutcome(picked.answer, None, False, asked)
        out = _ask(app, text, picked.owners, reply)
        out.question = asked
        return out
