"""Explore (§8.5): the call that answers a question, and the commit of the details it established."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from . import current, history
from .calendar import parse_date
from .call import run_world_call
from .config import Limits
from .engine import App
from .gitops import GitError
from .inputs import NOTES, call_input
from .lint import lint_tree
from .runner import CallFailed
from .schemas import _STR, _STRS, _obj
from .state import load_state
from .step import FAILURES, StepError
from .textio import read_text
from .tools import WorldTools

EXPLORE_SCHEMA = _obj(reply=_STR, established=_STRS)

_NOT_WRITTEN = ("established: you listed details but wrote none of them; write each into the knowledge base, "
                "current.md or the history, or return an empty list")
_NOT_LISTED = "established: you changed the world's files; list each detail you newly wrote"


@dataclass
class ExploreResult:
    reply: str
    established: list[str]
    prompt: int | None   # None when nothing was committed
    warning: str = ""    # the result is saved, but something is left for the user to do

    def text(self) -> str:
        if not self.established:
            return self.reply
        details = "\n".join(f"- {item}" for item in self.established)
        return f"{self.reply.rstrip()}\n\nNewly established:\n{details}"


def check_answer(answer: dict, limits: Limits) -> list[str]:
    errors = []
    words = len(answer["reply"].split())
    if not 1 <= words <= limits.reply_words:
        errors.append(f"reply: must have 1 to {limits.reply_words} words, it has {words}")
    if any(not item.strip() or item.splitlines() != [item] for item in answer["established"]):
        errors.append("established: each item must be one non-empty line")
    return errors


def run_explore(app: App, text: str, clarify: Callable[[str], str]) -> ExploreResult:
    """Answer the question and commit the details the call established, if any. Raises StepError."""
    repo, world, limits, cal = app.repo, app.world, app.limits, app.calendar
    prompt = repo.next_prompt()
    base = repo.head()
    date = load_state(world).date
    today = parse_date(date)

    entries = history.load(world)
    rows = history.prefetch(entries, history.load_reads(world), [text, read_text(world / current.PATH)],
                            repo.live_prompts()[-limits.history_recent_prompts:], limits)
    labels = history.labels(entries, limits.labels_shown)
    notes_text = read_text(world / NOTES)

    def make_tools(settled: dict) -> WorldTools:
        return WorldTools(world, "explore", limits, cal, today, prompt, clarify=clarify, settled=settled)

    def make_input(settled: dict) -> str:
        return call_input("explore", world, limits, date=date, register=app.cfg.register, user_text=text,
                          rows=[e.row() for e in rows], labels=labels, settled=settled)

    def lint(answer: dict, tools: WorldTools) -> list[str]:
        errors = lint_tree(world, repo, base, limits, cal, current_date=date, today=date, notes_text=notes_text)
        changed = bool(repo.changed_paths(base))
        if answer["established"] and not changed:
            errors.append(_NOT_WRITTEN)
        elif changed and not answer["established"]:
            errors.append(_NOT_LISTED)
        return errors

    try:
        answer, tools = run_world_call(app, "explore", make_tools=make_tools, make_input=make_input,
                                       schema=EXPLORE_SCHEMA, check=lambda a: check_answer(a, limits), lint=lint,
                                       reset=lambda: repo.reset_main(base))
    except CallFailed as e:
        repo.reset_main(base)
        raise StepError(FAILURES[e.reason].format(detail=e.detail)) from e

    reply, established = answer["reply"], answer["established"]
    if not repo.changed_paths(base):
        history.defer_reads(app.local_dir, tools.reads)
        return ExploreResult(reply, established, None)
    try:
        history.commit_reads(world, app.local_dir, tools.reads)
        repo.commit_main(f"[{app.cfg.world}] P-{prompt:04d} {date} | Explore")
        repo.tag_prompt(prompt)
    except Exception as e:
        repo.reset_main(base)
        raise StepError(f"The Explore result could not be saved: {e}") from e
    history.clear_pending(app.local_dir)
    warning = ""
    try:
        repo.push_prompt(prompt)
    except GitError as e:
        warning = (f"The Explore result is saved, but it could not be pushed to the remote: {e} "
                   "Push it with git before the next action.")
    return ExploreResult(reply, established, prompt, warning)
