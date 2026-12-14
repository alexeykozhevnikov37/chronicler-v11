from dataclasses import replace

import pytest

from chronicler.calendar import Span
from chronicler.decree import Answer
from chronicler.record import read_recent
from chronicler.runner import CallFailed, Stopped
from chronicler.state import load_state
from chronicler.step import Refused, StepError, answer_inquiry, run_step
from tests.fakes import (QUESTION, FakeClient, brief_of, continuity_with, first_brief, is_first_turn,
                         quiet_all, quiet_with, raise_once, response, role_of, scripted_agent,
                         text, verdict_text)
from tests.test_audit import archive_entity

POP_REPORT = {"headline": "The highlands are settled.", "report": "Clans settled the highlands in 105.",
              "entities": ["karth-city"]}


def late_once(agent, boundary, revivals=()):
    """Continuity reports one late inquiry in its first audit, then behaves like `continuity_with()`."""
    seen = []
    base = continuity_with()

    def script(files, kwargs):
        brief = brief_of(kwargs)
        if brief.get("mode") == "audit" and not seen:
            seen.append(1)
            ids = [m["id"] for m in brief.get("mandatory") or []]
            return [response(text(verdict_text(
                mandatory=[{"id": i, "reflected": True} for i in ids],
                inquiries=[{"agent": agent, "boundary": boundary}], revivals=list(revivals))))]
        return base(files, kwargs)
    return script


VETO = "The highlands stay without a lord this year."


def test_inquiry_pauses_step(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    r = run_step(app, Span(years=10))
    assert r.paused["inquiry"]["id"] == "I-1" and r.paused["inquiry"]["agent"] == "economy"
    assert "culture" not in [role_of(c) for c in app.client.calls]
    assert app.repo.live_prompts()[-1] == r.prompt and read_recent(app.main_world, 2, 1)[0]["paused"] is True
    with pytest.raises(StepError):
        run_step(app, Span(years=1))


def test_paused_state_round_trips(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    r = run_step(app, Span(years=10))
    paused = load_state(app.main_world).paused
    assert paused == r.paused and paused["late"] is False and paused["deferred"] == []
    assert paused["tick"]["tick"] == 1 and paused["tick"]["ran"] == ["environment", "arcana", "population", "economy"]
    assert paused["tick"]["next_role"] == "culture" and paused["tick"]["call_no"] == 4
    assert paused["step"] == {"prompts": [r.prompt], "end": "110-01-01", "inquiries": 1,
                              "span": {"years": 10, "months": 0, "days": 0}, "tick": None}
    assert paused["raise_base"] == paused["tick"]["done"][-1]["base"]
    assert paused["inquiry"] == {"id": "I-1", "question": QUESTION["question"], "boundary": "b-1",
                                 "agent": "economy"}
    assert paused["lead_up"] == ["Environment: Quiet.", "Arcana: Quiet.", "Population: Quiet.", "Economy: Quiet."]
    assert load_state(app.main_world).counters["inquiry"] == 2


def test_define_resumes_tick(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    p = run_step(app, Span(years=10)).prompt
    r = answer_inquiry(app, Answer("define", "The Velm clans rule the highlands."))
    eco = [brief_of(c) for c in app.client.calls if is_first_turn(c) and role_of(c) == "economy"]
    assert eco[-1]["revision"] == ["Apply the answer I-1 to the question you raised."]
    assert eco[-1]["mandatory"][-1] == {"id": "I-1", "kind": "answer", "text": "The Velm clans rule the highlands.",
                                        "about": ["velm"], "until": None, "boundary": "b-1", "replaces": ["b-1"]}
    assert [role_of(c) for c in app.client.calls if is_first_turn(c)][-4:] == ["culture", "factions", "conflict", "continuity"]
    assert r.prompt == p + 1 and r.paused is None and load_state(app.main_world).paused is None
    assert read_recent(app.main_world, 2, 1)[0]["paused"] is False
    audit = [brief_of(c) for c in app.client.calls if role_of(c) == "continuity" and brief_of(c)["mode"] == "audit"][-1]
    assert [c["role"] for c in audit["calls"]][:3] == ["environment", "arcana", "population"]   # pre-pause calls audited
    assert "# Tick 1, resumed" in (app.main_world / "ticks/0001.md").read_text(encoding="utf-8")


def test_answer_preflight_brief_carries_the_question(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    answer_inquiry(app, Answer("define", "The Velm clans rule the highlands."))
    pre = [brief_of(c) for c in app.client.calls if role_of(c) == "continuity" and brief_of(c)["mode"] == "preflight"]
    assert pre[-1]["kind"] == "answer" and pre[-1]["question"] == QUESTION["question"]


def test_veto_runs_no_call(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    n = len(app.client.calls)
    answer_inquiry(app, Answer("veto", VETO))
    assert role_of(next(c for c in app.client.calls[n:] if is_first_turn(c))) == "culture"
    audit = [brief_of(c) for c in app.client.calls if role_of(c) == "continuity"][-1]
    assert any("I-1" in call["mandatory"] for call in audit["calls"])
    assert first_brief(app.client, "culture")["mandatory"][-1]["kind"] == "veto"


def test_last_role_inquiry_resumes_without_rerunning_agents(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "conflict": raise_once("conflict")}))
    run_step(app, Span(years=10))
    assert load_state(app.main_world).paused["tick"]["agents_done"] is True
    n = len(app.client.calls)
    answer_inquiry(app, Answer("define", "The clans rule."))
    new = [(role_of(c), "revision" in brief_of(c)) for c in app.client.calls[n:] if is_first_turn(c)]
    assert new == [("continuity", False), ("conflict", True), ("continuity", False)]


def test_declined_answer_stays_paused(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    live = app.repo.live_prompts()
    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": continuity_with(
        preflight={"status": "declined", "conflicts": ["magic"]})}))
    head = app.repo.head()
    assert isinstance(answer_inquiry(app, Answer("define", "Dragons.")), Refused)
    assert load_state(app.main_world).paused is not None and app.repo.live_prompts() == live
    assert app.repo.head() == head


def test_needs_confirmation_answer_stays_paused(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": continuity_with(
        preflight={"status": "needs_confirmation", "conflicts": []})}))
    head = app.repo.head()
    r = answer_inquiry(app, Answer("define", "Dragons."))
    assert r == Refused("needs_confirmation", "") and app.repo.head() == head
    assert load_state(app.main_world).paused is not None


def test_answer_without_pause(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    with pytest.raises(StepError, match="no step is paused"):
        answer_inquiry(app, Answer("veto", VETO))


def test_inquiry_cap_defers(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, inquiries_per_step=0))
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    r = run_step(app, Span(years=10))
    assert r.paused is None and any(n.startswith("deferred inquiry from economy") for n in r.tick.notes)
    assert "culture" in [role_of(c) for c in app.client.calls]


def test_second_inquiry_is_asked_in_resumed_step(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy"),
                                            "culture": raise_once("culture")}))
    run_step(app, Span(years=10))
    r = answer_inquiry(app, Answer("veto", VETO))
    assert r.paused["inquiry"]["id"] == "I-2" and r.paused["inquiry"]["agent"] == "culture"
    assert r.paused["step"]["inquiries"] == 2 and len(r.paused["step"]["prompts"]) == 2
    assert app.repo.live_prompts()[-1] == r.prompt


def test_late_trip_resets_to_raising_agent(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": late_once("population", "b-1"),
                                            "population": quiet_with(**POP_REPORT)}))
    r = run_step(app, Span(years=10))
    assert r.paused["late"] is True and r.paused["inquiry"]["agent"] == "population"
    assert "event" not in r.paused["inquiry"]
    assert r.paused["inquiry"]["question"] == "Late boundary trip by Population on b-1."
    assert "Population: The highlands are settled." in r.paused["lead_up"]
    answer_inquiry(app, Answer("define", "The clans rule."))
    assert any("reset tick to before Population" in s for s in app.repo.subjects())
    pops = [brief_of(c) for c in app.client.calls if is_first_turn(c) and role_of(c) == "population"]
    assert len(pops) == 2 and pops[1]["mandatory"][-1]["id"] == "I-1" and "revision" not in pops[1]
    record = (app.main_world / "ticks/0001.md").read_text(encoding="utf-8")
    assert "## T1-1-environment" in record and "# Tick 1, resumed" in record
    assert "tick reset to before Population for I-1; calls after this re-run" in record
    st = load_state(app.main_world)
    assert st.paused is None and st.counters["inquiry"] == 2 and st.counters["tick"] == 2
    assert st.date == "110-01-01"


def test_late_trip_discards_revivals_of_the_reset_audit(app):
    archive_entity(app, "velm")
    revival = [{"id": "velm", "approved": True, "reason": "returns"}]
    app.client = FakeClient(scripted_agent({
        **quiet_all(), "continuity": late_once("population", "b-1", revivals=revival),
        "population": quiet_with(**POP_REPORT)}))
    r = run_step(app, Span(years=10))
    assert r.paused["late"] is True and r.paused["tick"]["revivals"] == []
    answer_inquiry(app, Answer("define", "The clans rule."))
    assert read_recent(app.main_world, 2, 1)[0]["revivals"] == []   # the re-run audit approved nothing
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_step(app, Span(years=1))
    assert not (app.main_world / "factions/velm.md").exists()


def test_late_trip_reruns_every_role_after_the_raiser_despite_the_ceiling(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, calls_per_tick=10))
    conflict = quiet_with(
        headline="Velm is conquered.", entities=["velm"],
        inbox_out=[{"to": "factions", "kind": "effect", "about": ["velm"], "when": "105-01-01",
                    "text": "Velm is now ruled by Karth."}])
    app.followups = lambda ts, ctx, items: [i.id for i in items]
    app.client = FakeClient(scripted_agent({
        **quiet_all(), "continuity": late_once("population", "b-1"),
        "population": quiet_with(**POP_REPORT), "conflict": conflict}))
    run_step(app, Span(years=10))
    paused = load_state(app.main_world).paused
    assert paused["tick"]["call_no"] == 9 and paused["tick"]["spent"] == 9   # 7 agents, a follow-up, the audit
    r = answer_inquiry(app, Answer("define", "The clans rule."))
    for role in ("population", "economy", "culture", "factions", "conflict"):
        firsts = [c for c in app.client.calls if is_first_turn(c) and role_of(c) == role
                  and brief_of(c).get("mode") == "tick" and "revision" not in brief_of(c)]
        assert len(firsts) == 2, role
    assert not any("call ceiling" in n for n in r.tick.notes)


def test_failed_resume_stays_paused_and_rewind_returns_to_pause(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    tag_head = app.repo.head()
    app.client = FakeClient(scripted_agent({**quiet_all(), "culture": lambda f, kw: [response(stop="refusal")]}))
    with pytest.raises(StepError):
        answer_inquiry(app, Answer("veto", VETO))
    assert app.repo.head() == tag_head and load_state(app.main_world).paused is not None
    app.client = FakeClient(scripted_agent(quiet_all()))
    answer_inquiry(app, Answer("veto", VETO))
    app.repo.rewind()
    assert load_state(app.main_world).paused is not None


def test_unclear_answer_stays_paused(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    live = app.repo.live_prompts()
    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": continuity_with(
        preflight={"status": "unclear", "conflicts": []})}))
    head = app.repo.head()
    r = answer_inquiry(app, Answer("define", "Maybe clans, maybe kings?"))
    assert r == Refused("unclear", "") and app.repo.head() == head and load_state(app.main_world).paused is not None
    assert app.repo.live_prompts() == live


def test_veto_uses_chosen_text_and_fate_phase(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    events = []
    app.progress = events.append
    answer_inquiry(app, Answer("veto", VETO))
    assert first_brief(app.client, "culture")["mandatory"][-1]["text"] ==         VETO
    assert events[0] == {"kind": "phase", "phase": "fate"} and {"kind": "phase", "phase": "normal"} in events


def test_stopped_during_answer_stays_paused(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    head, live = app.repo.head(), app.repo.live_prompts()

    def culture(files, kwargs):
        app.stop.set()
        return quiet_with()(files, kwargs)
    app.client = FakeClient(scripted_agent({**quiet_all(), "culture": culture}))
    with pytest.raises(Stopped):
        answer_inquiry(app, Answer("veto", VETO))
    assert app.repo.head() == head and app.repo.live_prompts() == live
    assert load_state(app.main_world).paused is not None


def test_answer_needs_a_kind_and_text(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    for bad in (Answer("veto", " "), Answer("delegate", "x")):
        with pytest.raises(StepError):
            answer_inquiry(app, bad)


@pytest.mark.parametrize("exc", [CallFailed("refusal"), Stopped()])
def test_end_of_step_failure_keeps_the_step_paused(app, exc):
    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": raise_once("economy")}))
    run_step(app, Span(years=10))
    head, live = app.repo.head(), app.repo.live_prompts()
    paused = load_state(app.main_world).paused

    def hook(step):
        raise exc
    app.end_of_step = hook
    app.client = FakeClient(scripted_agent(quiet_all()))
    with pytest.raises(StepError, match="Chronicler failed") if isinstance(exc, CallFailed) else pytest.raises(Stopped):
        answer_inquiry(app, Answer("veto", VETO))
    assert app.repo.head() == head and app.repo.live_prompts() == live
    assert load_state(app.main_world).paused == paused


def test_late_trip_resets_to_the_named_agent(app):
    runs = []

    def economy(files, kwargs):
        if is_first_turn(kwargs) and brief_of(kwargs).get("mode") == "tick":
            runs.append(len(runs) + 1)
        return quiet_with(headline=f"Economy run {runs[-1]}.")(files, kwargs)

    app.client = FakeClient(scripted_agent({**quiet_all(), "economy": economy,
                                            "continuity": late_once("economy", "b-1")}))
    r = run_step(app, Span(years=10))
    assert r.paused["late"] is True and r.paused["inquiry"]["agent"] == "economy"
    assert (app.main_world / "reports/economy.md").read_text(encoding="utf-8").count("Economy run 1.") == 1
    answer_inquiry(app, Answer("define", "The clans rule."))
    assert runs == [1, 2]
    assert "Economy run 2." in (app.main_world / "reports/economy.md").read_text(encoding="utf-8")
    assert "Economy run 1." not in (app.main_world / "reports/economy.md").read_text(encoding="utf-8")
    assert load_state(app.main_world).paused is None
