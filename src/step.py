"""One step (§8.3): the call that covers a span, and the commit that ends it."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass

from src import actions

from . import chronicle, current, history
from .blocks import Choice, ChoiceBlock
from .calendar import Period, Span, parse_date, period_dict
from .call import run_world_call
from .config import Limits
from .engine import App
from .gitops import GitError
from .inputs import NOTES, call_input
from .lint import lint_tree
from .runner import CallFailed
from .schemas import _STR, _obj
from .state import State, load_state, save_state
from .textio import read_text
from .tools import WorldTools

STEP_SCHEMA = _obj(headline=_STR, narrative=_STR)

FAILURES = {   # why a call failed, for the user; Explore says the same
    "turn_limit": "The Chronicler did not finish within its turns.",
    "invalid_answer": "The Chronicler's answer was still invalid after its corrections.",
    "lint": "The world's files were still wrong after the Chronicler's revisions.",
    "cut_off": "The Chronicler's answer was cut off too often.",
    "api": "The model API failed: {detail}",
    "refusal": "The Chronicler declined to answer.",
}


class StepError(Exception):
    """The step is abandoned; the message is for the user."""


@dataclass
class StepResult:
    prompt: int
    date: str
    headline: str
    narrative: str
    notes: list[str]
    warning: str = ""   # the step is saved, but something is left for the user to do


def check_headline(headline: str, limits: Limits) -> list[str]:
    if not (headline.strip() and len(headline) <= limits.headline_chars) or headline.splitlines() != [headline]:
        return [f"headline: must be one line of 1 to {limits.headline_chars} characters"]
    return []


def check_answer(answer: dict, limits: Limits) -> list[str]:
    errors = check_headline(answer["headline"], limits)
    words = len(answer["narrative"].split())
    if not 1 <= words <= limits.narrative_words:
        errors.append(f"narrative: must have 1 to {limits.narrative_words} words, it has {words}")
    return errors


def run_step(app: App, span: Span, *, decree: str | None = None, notes: list[tuple[str, str | None]] = (),
             ask_user: Callable[[ChoiceBlock], Choice]) -> StepResult:
    """Run the call over the span and commit what it did as one prompt. Raises StepError."""
    repo, world, limits, cal = app.repo, app.world, app.limits, app.calendar
    prompt = repo.next_prompt()
    base = repo.head()
    today = parse_date(load_state(world).date)
    end = cal.add(today, span)
    period = period_dict(cal, Period(today, end))
    note_lines: list[str] = []

    def prepare() -> None:
        nonlocal note_lines
        if notes:
            note_lines = actions.write_notes(app, list(notes), prompt)

    def reset() -> None:
        repo.reset_main(base)
        prepare()

    prepare()
    entries = history.load(world)
    rows = history.prefetch(entries, history.load_reads(world), [decree or "", read_text(world / current.PATH)],
                            repo.live_prompts()[-limits.history_recent_prompts:], limits)
    labels = history.labels(entries, limits.labels_shown)
    notes_text = read_text(world / NOTES)

    def make_tools(settled: dict) -> WorldTools:
        return WorldTools(world, "step", limits, cal, end, prompt, ask_user=ask_user, settled=settled)

    def make_input(settled: dict) -> str:
        return call_input("step", world, limits, date=str(today), period=period, register=app.cfg.register,
                          user_text=decree or "", rows=[e.row() for e in rows], labels=labels, settled=settled)

    def lint(answer: dict, tools: WorldTools) -> list[str]:
        return lint_tree(world, repo, base, limits, cal, current_date=str(end), today=str(end),
                         notes_text=notes_text)

    try:
        answer, tools = run_world_call(app, "step", make_tools=make_tools, make_input=make_input,
                                       schema=STEP_SCHEMA, check=lambda a: check_answer(a, limits), lint=lint,
                                       reset=reset)
    except CallFailed as e:
        repo.reset_main(base)
        raise StepError(FAILURES[e.reason].format(detail=e.detail)) from e

    headline, narrative = answer["headline"], answer["narrative"]
    try:
        history.commit_reads(world, app.local_dir, tools.reads)
        chronicle.write_entry(world, prompt, period["from"], period["to"], headline, narrative)
        save_state(world, State(str(end), asdict(span)))
        repo.commit_main(f"[{app.cfg.world}] P-{prompt:04d} {end} | {headline}")
        repo.tag_prompt(prompt)
    except Exception as e:
        repo.reset_main(base)
        raise StepError(f"The step could not be saved: {e}") from e
    history.clear_pending(app.local_dir)
    warning = ""
    try:
        repo.push_prompt(prompt)
    except GitError as e:
        warning = (f"The step is saved, but it could not be pushed to the remote: {e} "
                   "Push it with git before the next action.")
    return StepResult(prompt, str(end), headline, narrative, note_lines, warning)
