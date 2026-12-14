import json
import re
from dataclasses import replace
import shutil

import pytest

from chronicler.blocks import Choice
from chronicler.calendar import Span
from chronicler.messages import ABANDONED
from chronicler.runner import Stopped
from chronicler.session import Rejected, SessionError, WorldSession, status_line
from tests.repo_builders import build_genesis_repo
from tests.test_explore import routes
from tests.fakes import (response, DECREE, Asker, FakeClient, chron_defaults, chron_json, intakes, kind_of, narrating,
                         preflights, quiet_all, quiet_with, raise_once, scripted_agent)


@pytest.fixture
def session(tmp_path, world, settings, repo_cls):
    build_genesis_repo(repo_cls, world, tmp_path, main=settings.worlds_home / "testia",
                       agent=settings.worlds_home / ".agents" / "testia")
    s = WorldSession.open(settings, "testia", FakeClient([]), lambda e: None)
    yield s
    s.close()


def test_status_line():
    assert status_line("Valdoria", "3899-11-07", None) == "Valdoria Year 3899"
    assert status_line("Valdoria", "3899-11-07", {"years": 23, "months": 0, "days": 0}) == "Valdoria Year 3899"
    assert status_line("Valdoria", "3899-11-07", {"years": 0, "months": 6, "days": 0}) == "Valdoria Year 3899 Month 11"
    assert status_line("Valdoria", "3899-11-07", {"years": 2, "months": 0, "days": 3}) == "Valdoria Year 3899 Month 11 Day 7"


def test_genesis_message_and_lock(session, settings):
    assert session.messages.items[0].kind == "genesis" and session.messages.items[0].state == "done"
    assert session.messages.items[0].text == "Testia" and session.messages.items[0].prompts == [1]
    with pytest.raises(SessionError):
        WorldSession.open(settings, "testia", FakeClient([]), print)


def test_observe_message(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("Ten quiet years.")}))
    m = session.observe(Span(years=10))
    assert m.text == "Observe: 10 years" and m.state == "done" and m.parts[-1].text == "Ten quiet years.\n"
    assert any(d["kind"] == "agent" for d in m.debug) and any(d["kind"] == "chronicler" for d in m.debug)
    st = session.status()
    assert st.line == "Testia Year 110" and st.can_undo and not st.paused and not st.busy


def test_observe_text_shows_chosen_span(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."),
        **chron_defaults(), "chronicler:span": lambda kw: [chron_json(
            {"years": 400, "months": 0, "days": 0, "reason": "quiet times"})]}))
    seen = []
    session.app.progress = lambda e: seen.append(session.messages.items[-1].text) if e["kind"] == "span" else None
    m = session.observe(None)
    assert seen == ["Observe: 400 years"]   # already changed while the step is running
    assert m.text == "Observe: 400 years"


def test_inquiry_options_never_recorded(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."),
        "economy": raise_once("economy"), "chronicler:inquiry_block": lambda kw: [chron_json(
            {"brief": "Snow fell. Who rules the highlands?", "definitions": ["SECRET-A rules.", "SECRET-B rules."],
             "does_not_happen": "SECRET-C: nobody."})]}))
    m = session.observe(Span(years=10))
    assert m.state == "paused" and m.parts[-1].block["options"][0] == "SECRET-A rules."
    m = session.answer_inquiry(Choice(1, "The clans rule."))
    assert m.state == "done" and m.parts[-2].chosen["option"] == 1
    repo = session.app.repo
    blob = repo.history_text()
    assert not any(s in blob for s in ("SECRET-A", "SECRET-B", "SECRET-C"))
    later = session.app.client.calls[[kind_of(c) for c in session.app.client.calls].index("inquiry_block") + 1:]
    assert not any("SECRET" in json.dumps(c["messages"], default=vars) for c in later)


def test_unclear_answer_keeps_block(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."), "economy": raise_once("economy")}))
    session.observe(Span(years=10))
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "continuity": preflights("unclear", notes="Say who rules.")}))
    phases = []
    session.app.progress = lambda e: phases.append(e) if e.get("kind") == "phase" else None
    m = session.answer_inquiry(Choice(1, "maybe?"))
    assert m.state == "paused" and m.parts[-1].block["error"] == "Say who rules." and m.parts[-1].chosen is None
    assert phases[0]["phase"] == "fate" and phases[-1]["phase"] == "normal"


def test_undo_answer_returns_to_pause(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."), "economy": raise_once("economy")}))
    session.observe(Span(years=10))
    session.answer_inquiry(Choice(4, "Nobody claims them."))
    notice = session.undo()
    m = session.messages.last()
    assert m.state == "paused" and m.parts[-1].chosen is None and session.status().paused
    assert re.fullmatch(r"Undone: the answer to the Inquiry\. The world is back at 100-01-01",
                        notice.text)


def test_undo_pausing_prompt_removes_message(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."), "economy": raise_once("economy")}))
    session.observe(Span(years=10))
    session.undo()
    assert len(session.messages.items) == 1 and not session.status().paused


def test_undo_observe_and_genesis_only(session):
    with pytest.raises(SessionError):
        session.undo()
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N.")}))
    session.observe(Span(years=10))
    notice = session.undo()
    assert re.fullmatch(r"Undone: Observe: 10 years\. The world is back at 100-01-01",
                        notice.text)
    assert len(session.messages.items) == 1 and not session.status().can_undo


def test_stop_during_block_abandons(session, settings):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "continuity": preflights("needs_confirmation"), "chronicler:intake": intakes(DECREE("Tithes end.", "permanent"))}))
    with pytest.raises(Stopped):
        session.intervene("Tithes end.", Span(years=1), Asker(raise_=Stopped()))
    session.close()
    again = WorldSession.open(settings, "testia", FakeClient([]), print)
    try:
        assert again.messages.last().state == "abandoned" and again.messages.last().parts[0].text == ABANDONED
        assert again.app.repo.live_prompts() == [1]
    finally:
        again.close()


def test_rejected_intervention_drops_message(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "continuity": preflights("unclear", notes="Which king?"), "chronicler:intake": intakes(DECREE("The king dies.", "instant"))}))
    r = session.intervene("The king dies.", Span(years=1), Asker())
    assert r == Rejected("Which king?", "The king dies.") and len(session.messages.items) == 1


def test_intervene_block_recorded(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."),
        "continuity": preflights("needs_confirmation", "accepted"),
        "chronicler:intake": intakes(DECREE("Tithes end.", "permanent"), note="Keep it short.")}))
    m = session.intervene("Tithes end.", None, Asker(Choice(1, "Tithes end in the lowlands.")))
    assert m.text == "Intervene: 1 year" and m.state == "done"
    block = next(p for p in m.parts if p.type == "block")
    assert block.chosen["option"] == 1 and block.prompt == 2 and block.chosen["prompt"] == 2
    assert [p.type for p in m.parts][-2:] == ["note", "narrative"]


def test_explore_message(session):
    session.app.client = FakeClient(scripted_agent({**chron_defaults(),
        "chronicler:explore_route": lambda kw: [chron_json({
            "path": "ask", "question": "", "owners": ["economy"], "answer": ""})],
        "economy": quiet_with(),
        "chronicler:explore_answer": lambda kw: [chron_json({"answer": "Karth is a grain kingdom."})]}))
    m = session.explore("How is trade?", lambda q: "")
    assert m.kind == "explore" and m.state == "done" and m.parts[-1].text == "Karth is a grain kingdom."


def test_answer_failure_keeps_pause_and_retry(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."), "economy": raise_once("economy")}))
    session.observe(Span(years=10))
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "continuity": lambda files, kw: [response(stop="refusal")]}))
    m = session.answer_inquiry(Choice(1, "The clans rule."))
    assert m.state == "paused" and m.parts[-1].block["error"] and m.parts[-1].chosen is None
    assert not any(p.type == "error" for p in m.parts) and session.status().paused
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N.")}))
    assert session.answer_inquiry(Choice(1, "The clans rule.")).state == "done"


def test_confirm_then_cap_blocks_are_distinct(session):
    session.app.cfg = replace(session.app.cfg, limits=replace(session.app.cfg.limits, canon_decrees=1))
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."),
        "continuity": preflights("needs_confirmation", "accepted"),
        "chronicler:intake": intakes(DECREE("Tithes end.", "permanent"), DECREE("The council ends tithes.", "permanent"))}))
    m = session.intervene("Tithes end.", Span(years=1), Asker(Choice(2, "x"), Choice(2, "y")))
    blocks = [p for p in m.parts if p.type == "block"]
    assert [p.block["kind"] for p in blocks] == ["confirm", "cap"]
    assert [p.chosen["option"] for p in blocks] == [2, 2] and blocks[0].chosen["text"] == "x"


def test_failures_become_error_parts(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "chronicler:span": lambda kw: [response(stop="refusal")]}))
    m = session.observe(None)
    assert m.state == "failed" and m.parts[-1].type == "error" and session.app.call_log == []
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "continuity": preflights("declined", notes="Impossible."),
        "chronicler:intake": intakes(DECREE("The sun dies.", "instant"))}))
    m = session.intervene("The sun dies.", Span(years=1), Asker())
    assert m.state == "failed" and m.parts[-1].type == "error" and m.parts[-1].text == "Impossible."


def test_explore_question_and_give_up(session):
    session.app.client = FakeClient(scripted_agent({**chron_defaults(),
        "chronicler:explore_route": routes({"path": "clarify", "question": "Which Velm?"},
                                           {"path": "unclear", "answer": "Still unclear."})}))
    m = session.explore("Velm?", lambda q: "the hold")
    assert m.state == "done" and [p.type for p in m.parts] == ["question", "text"]
    assert m.parts[0].text == "Which Velm?" and m.parts[0].reply == "the hold" and m.parts[1].text == "Still unclear."


def test_stop_during_explore_question(session, settings):
    session.app.client = FakeClient(scripted_agent({**chron_defaults(),
        "chronicler:explore_route": routes({"path": "clarify", "question": "Which Velm?"})}))

    def stop(q):
        raise Stopped()
    with pytest.raises(Stopped):
        session.explore("Velm?", stop)
    session.close()
    again = WorldSession.open(settings, "testia", FakeClient([]), print)
    try:
        assert again.messages.last().state == "abandoned" and again.messages.last().parts[0].text == ABANDONED
        assert again.app.repo.live_prompts() == [1]
    finally:
        again.close()


def test_answer_after_explore_while_paused(session):
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N."), "economy": raise_once("economy")}))
    paused = session.observe(Span(years=10))
    assert paused.state == "paused"
    session.app.client = FakeClient(scripted_agent({**chron_defaults(),
        "chronicler:explore_route": lambda kw: [chron_json({
            "path": "ask", "question": "", "owners": ["economy"], "answer": ""})],
        "economy": quiet_with(),
        "chronicler:explore_answer": lambda kw: [chron_json({"answer": "Karth is a grain kingdom."})]}))
    explored = session.explore("How is trade?", lambda q: "")
    assert session.messages.last() is explored and session.status().paused
    session.app.client = FakeClient(scripted_agent({**quiet_all(), **narrating("N.")}))
    m = session.answer_inquiry(Choice(1, "The clans rule."))
    assert m is paused and m.state == "done" and not session.status().paused


def test_genesis_message_carries_the_debug_entries(tmp_path, world, settings, repo_cls):
    from chronicler.worlds import GENESIS_DEBUG
    main = settings.worlds_home / "testia"
    r = repo_cls.init(main, settings.worlds_home / ".agents" / "testia")
    shutil.copytree(world, main, dirs_exist_ok=True)
    r.commit_main("genesis")
    r.tag_prompt(1)
    (r.local_dir / GENESIS_DEBUG).write_text('[{"kind": "chronicler", "call": "genesis-world"}]', encoding="utf-8")
    s = WorldSession.open(settings, "testia", FakeClient([]), lambda e: None)
    try:
        assert s.messages.items[0].kind == "genesis"
        assert s.messages.items[0].debug == [{"kind": "chronicler", "call": "genesis-world"}]
    finally:
        s.close()


def test_set_units_changes_what_the_next_call_gets(session):
    assert session.app.cfg.units == "SI"
    session.set_units("US")
    assert session.app.cfg.units == "US" and session.app.env.units == "US"


def test_set_tone_changes_what_the_next_call_gets(session):
    assert (session.app.cfg.tone, session.app.env.tone) == ("all-round", "all-round")
    session.set_tone("other", "Dry and grim")
    assert (session.app.env.tone, session.app.env.tone_note) == ("other", "Dry and grim")
    assert session.app.env.tone_dir == session.app.cfg.tone_dir
