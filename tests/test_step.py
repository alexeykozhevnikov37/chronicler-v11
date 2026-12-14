import pytest

from chronicler.calendar import Span, WorldDate
from chronicler.notes import NoteChange
from chronicler.runner import CallFailed, Stopped
from chronicler.state import load_state
from chronicler.step import StepError, answer_inquiry, run_step
from chronicler.decree import Answer
from chronicler.textio import read_text
from tests.fakes import (FakeClient, brief_of, continuity_with, fail_first, quiet_all, quiet_with,
                         raise_once, response, role_of, scripted_agent)


def test_retry_once_then_step_completes(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": fail_first(quiet_with())}))
    r = run_step(app, Span(years=10))
    assert any("economy call failed (refusal); retried" in n for n in r.tick.notes)


def test_failed_tick_abandons_prompt(app):
    head, live = app.repo.head(), app.repo.live_prompts()
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": lambda f, kw: [response(stop="refusal")]}))
    with pytest.raises(StepError, match="Economy failed"):
        run_step(app, Span(years=10))
    assert app.repo.head() == head and app.repo.live_prompts() == live
    assert app.repo.is_clean()
    assert app.repo.call_branches() == []


def test_failed_tick_drops_the_note_too(app):
    head = app.repo.head()
    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": lambda f, kw: [response(stop="refusal")]}))
    with pytest.raises(StepError, match="Continuity failed"):
        run_step(app, Span(years=10), note=NoteChange("- [n-01] Be brief. (source: P-0002)\n", "Noted."))
    assert app.repo.head() == head and read_text(app.main_world / "world_notes.md") == ""


def test_stop_before_tick(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    app.stop.set()
    with pytest.raises(Stopped):
        run_step(app, Span(years=40))
    assert app.repo.call_branches() == []


def test_stopped_inside_tick_abandons_prompt(app):
    head, live = app.repo.head(), app.repo.live_prompts()

    def culture(files, kwargs):
        app.stop.set()
        return quiet_with()(files, kwargs)
    app.client = FakeClient(scripted_agent({**quiet_all(), "culture": culture}))
    with pytest.raises(Stopped):
        run_step(app, Span(years=10))
    assert app.repo.head() == head and app.repo.live_prompts() == live
    assert load_state(app.main_world).date == "100-01-01"


def test_note_inside_prompt_and_rewound(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    note = NoteChange("- [n-01] Name towns in the old tongue. (source: P-0002)\n", "Noted.")
    r = run_step(app, Span(years=1), note=note)
    subjects = app.repo.subjects(f"P-0001..P-{r.prompt:04d}")
    assert any(s.endswith("| note") for s in subjects)
    assert "old tongue" in brief_of([c for c in app.client.calls if role_of(c) == "economy"][0])["world_notes"]
    app.repo.rewind()
    assert read_text(app.main_world / "world_notes.md") == ""


def test_last_span_and_hooks(app):
    seen = []
    app.end_of_tick = lambda ts, ctx: setattr(ctx.state, "open_threads", f"after {ts.tick}")
    app.end_of_step = lambda step: seen.append((step.tick, step.span))
    app.client = FakeClient(scripted_agent(quiet_all()))
    r = run_step(app, Span(years=60))
    s = load_state(app.main_world)
    assert s.last_span == {"years": 60, "months": 0, "days": 0} and s.open_threads == "after 1"
    assert seen == [(1, {"years": 60, "months": 0, "days": 0})]
    assert r.tick.period.end == WorldDate(160, 1, 1)
    assert app.repo.last_subject() == "[testia] P2 160-01-01 | end of step"
    assert app.repo.head() == app.repo.head("P-0002")


def test_paused_step_keeps_span_and_tick(app):
    ended = []
    app.end_of_step = ended.append
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    r = run_step(app, Span(years=10))
    assert r.paused["step"]["span"] == {"years": 10, "months": 0, "days": 0} and r.paused["step"]["tick"] is None
    assert ended == [] and r.tick is None
    app.client = FakeClient(scripted_agent(quiet_all()))
    answer_inquiry(app, Answer("veto", "The highlands stay without a lord this year."))
    assert [(s.tick, s.span["years"], s.prompts) for s in ended] == [(1, 10, [2, 3])]
    assert load_state(app.main_world).last_span["years"] == 10


@pytest.mark.parametrize("exc", [CallFailed("refusal"), Stopped()])
def test_end_of_step_failure_abandons_prompt(app, exc):
    head, live = app.repo.head(), app.repo.live_prompts()

    def hook(step):
        raise exc
    app.end_of_step = hook
    app.client = FakeClient(scripted_agent(quiet_all()))
    with pytest.raises(StepError, match="Chronicler failed") if isinstance(exc, CallFailed) else pytest.raises(Stopped):
        run_step(app, Span(years=10))
    assert app.repo.head() == head and app.repo.live_prompts() == live
    assert load_state(app.main_world).last_span is None and app.repo.is_clean()


def test_end_of_step_failure_abandons_intervention(app):
    from chronicler.decree import Decree
    from chronicler.step import run_intervention
    head, live = app.repo.head(), app.repo.live_prompts()
    app.end_of_step = lambda step: (_ for _ in ()).throw(CallFailed("refusal"))
    app.client = FakeClient(scripted_agent(quiet_all()))
    with pytest.raises(StepError, match="Chronicler failed"):
        run_intervention(app, Span(years=1), [(Decree("Velm swears.", "instant", None, ["velm"]), [])])
    assert app.repo.head() == head and app.repo.live_prompts() == live


def test_end_of_tick_is_not_called_for_a_zero_pass(app):
    from chronicler.calendar import Calendar
    from chronicler.tick import _world_yaml, run_zero_pass
    called = []
    app.end_of_tick = lambda ts, ctx: called.append(ts.tick)
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_zero_pass(app, Calendar.from_world(_world_yaml(app.main_world)), 2, "explore", [], ["factions"])
    assert called == []


def test_blocked_guard_raises_step_error_with_its_message(app, tamper):
    tamper.add_foreign_commit("stray.txt", "x\n")
    with pytest.raises(StepError, match="commits not made by the Chronicler"):
        run_step(app, Span(years=1))
