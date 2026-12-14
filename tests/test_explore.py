import pytest

from chronicler.explore import COULD_NOT_ANSWER, run_explore
from chronicler.runner import Stopped
from chronicler.state import load_state, save_state
from chronicler.textio import read_text
from tests.fakes import (FakeClient, brief_of, is_first_turn, chron_defaults, chron_json, continuity_with, first_brief, kind_of,
                         payload_of, quiet_all, quiet_with, report_text, response, role_of, scripted_agent, text as text_block, tool)

DEFAULT_ROUTE = {"path": "future", "question": "", "owners": [], "answer": "Only the passing of time will tell."}


def chron_calls(client, kind):
    return [c for c in client.calls if role_of(c) == "chronicler" and kind_of(c) == kind]


def routes(*partials):
    """The route answers in turn (the last repeats); missing fields take their defaults."""
    seen = []

    def script(kwargs):
        if not any(m["role"] == "assistant" for m in kwargs["messages"]):
            seen.append(1)
        return [chron_json({**DEFAULT_ROUTE, **partials[min(len(seen), len(partials)) - 1]})]
    return script


def test_clarify_once_then_give_up(app):
    app.client = FakeClient(scripted_agent({**chron_defaults(),
        "chronicler:explore_route": routes({"path": "clarify", "question": "Which Velm, the hold or the river?"},
                                           {"path": "unclear", "answer": "Still unclear what you ask."})}))
    asked = []
    o = run_explore(app, "Tell me about Velm.", lambda q: asked.append(q) or "both")
    assert asked == ["Which Velm, the hold or the river?"] and o.answer == "Still unclear what you ask." and o.gave_up
    assert o.question == asked[0] and o.prompt is None
    routed = [payload_of(c) for c in app.client.calls if kind_of(c) == "explore_route"]
    assert routed[0]["clarification"] is None and routed[1]["clarification"] == "both"


BAD_ROUTES = {
    "second clarify": ({"path": "clarify", "question": "Which?"}, {"path": "clarify", "question": "Again?"}),
    "unclear without reply": ({"path": "unclear", "answer": "No idea."},),
    "ask without owner": ({"path": "ask", "owners": []},),
    "too many owners": ({"path": "ask", "owners": ["environment", "population", "economy"]},),
    "arcana without magic": ({"path": "ask", "owners": ["arcana"]},),
    "owner order": ({"path": "ask", "owners": ["economy", "population"]},),
    "empty boundary answer": ({"path": "boundary", "answer": ""},),
}


@pytest.mark.parametrize("name", list(BAD_ROUTES))
def test_route_check(app, name):
    from chronicler.explore import route
    if name == "arcana without magic":
        w = app.main_world / "world.yaml"
        w.write_text(read_text(w).replace("magic: low", "magic: none"), encoding="utf-8", newline="\n")
    reply = "both" if name == "second clarify" else None
    pair = [chron_json({**DEFAULT_ROUTE, **BAD_ROUTES[name][-1]}), chron_json({**DEFAULT_ROUTE, "path": "future"})]
    app.client = FakeClient(scripted_agent({**chron_defaults(), "chronicler:explore_route": lambda kw: pair}))
    assert route(app, "Tell me.", reply).path == "future"
    calls = chron_calls(app.client, "explore_route")
    assert len(calls) == 2 and "invalid" in str(calls[1]["messages"][-1]["content"])


def adds_detail(world):
    def script(files, kwargs):
        path = "population/karth-city.md"
        text = read_text(world / path) + "\nThe people eat barley bread.\n"
        return [response(tool("write_files", {"files": [{"path": path, "content": text}]}, "w1"), stop="tool_use"),
                response(text_block(report_text(log="Barley bread.")))]
    return script


BAD_AUDIT = {"violations": [{"agent": "population", "file": "population/karth-city.md", "rule": "r1",
                             "stands": "s", "fix": "f"}]}


def audits(client):
    return [c for c in client.calls if role_of(c) == "continuity" and brief_of(c).get("mode") == "audit"
            and is_first_turn(c)]


def revisions(client):
    return [c for c in client.calls if role_of(c) == "population" and "revision" in brief_of(c)
            and is_first_turn(c)]


def bad_then_clean():
    seen = []

    def script(files, kwargs):
        if brief_of(kwargs).get("mode") == "audit" and is_first_turn(kwargs):
            seen.append(1)
        return continuity_with(audit=BAD_AUDIT if len(seen) <= 1 else None)(files, kwargs)
    return script


ROUTE_POPULATION = {"path": "ask", "owners": ["population"]}


def answering(report, **fields):
    """An agent that writes nothing and answers `report`."""
    return lambda files, kwargs: [response(text_block(report_text(report=report, **fields)))]


def answer_with(text):
    return lambda kw: [chron_json({"answer": text})]


def ticks_files(app):
    folder = app.main_world / "ticks"
    return sorted(p.name for p in folder.glob("*")) if folder.is_dir() else []


def reports_snapshot(app):
    folder = app.main_world / "reports"
    return {p.name: read_text(p) for p in folder.glob("*")} if folder.is_dir() else {}


def test_agent_answer_reaches_the_reply(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "economy": answering("Grain is dear."),
        "chronicler:explore_route": routes({"path": "ask", "owners": ["economy"]}),
        "chronicler:explore_answer": answer_with("Grain costs a great deal.")}))
    o = run_explore(app, "How dear is grain?", lambda q: pytest.fail("no question expected"))
    assert o.answer == "Grain costs a great deal." and o.prompt is None and not o.gave_up
    given = payload_of(chron_calls(app.client, "explore_answer")[0])
    assert given["answers"] == [{"role": "economy", "answer": "Grain is dear."}]
    assert given["newly_established"] == [] and given["paused"] is False
    assert given["text"] == "How dear is grain?" and given["today"] == "100-01-01"


def test_explore_without_changes_leaves_no_trace(app):
    head, prompts, ticks = app.repo.head(), app.repo.live_prompts(), ticks_files(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "population": answering("People eat what they grow."),
        "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    o = run_explore(app, "What do people eat?", lambda q: "")
    assert o.prompt is None
    assert app.repo.head() == head and app.repo.live_prompts() == prompts and ticks_files(app) == ticks
    assert not [c for c in app.client.calls if role_of(c) == "continuity"]
    assert len(chron_calls(app.client, "explore_answer")) == 1


def test_explore_with_a_change_is_audited_and_tagged(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "population": adds_detail(app.main_world),
        **chron_defaults(), "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    o = run_explore(app, "What do people eat in Karth City?", lambda q: "")
    assert o.prompt == 2 and app.repo.live_prompts() == [1, 2]
    assert len(audits(app.client)) == 1
    assert (app.main_world / "ticks/P-0002-explore.md").exists()
    newly = payload_of(chron_calls(app.client, "explore_answer")[0])["newly_established"]
    assert [n["path"] for n in newly] == ["population/karth-city.md"]
    assert "The people eat barley bread." in newly[0]["added"]
    b = first_brief(app.client, "population")
    assert b["mode"] == "explore" and b["question"] == "What do people eat in Karth City?"


def test_second_agent_gets_the_first_answer(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "population": answering("People eat barley."), "economy": answering("Barley is cheap."),
        "chronicler:explore_route": routes({"path": "ask", "owners": ["population", "economy"]})}))
    run_explore(app, "What do people eat?", lambda q: "")
    assert first_brief(app.client, "population")["answers"] == []
    assert first_brief(app.client, "economy")["answers"] == [{"role": "population", "answer": "People eat barley."}]
    given = payload_of(chron_calls(app.client, "explore_answer")[0])
    assert [a["role"] for a in given["answers"]] == ["population", "economy"]


def test_explore_dossier_comes_from_the_question(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "population": answering("About 20,000 people."),
        "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    run_explore(app, "How many people live in Karth City?", lambda q: "")
    own = first_brief(app.client, "population")["dossier"]["own"]
    assert [d["path"] for d in own] == ["population/karth-city.md"]


def test_explore_writes_no_report_file(app):
    before = reports_snapshot(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), "population": adds_detail(app.main_world),
        **chron_defaults(), "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    o = run_explore(app, "What do people eat in Karth City?", lambda q: "")
    assert o.prompt == 2 and "The people eat barley bread." in read_text(app.main_world / "population/karth-city.md")
    assert reports_snapshot(app) == before


def test_explore_while_paused_cannot_write(app):
    s = load_state(app.main_world); s.paused = {"inquiry": {}}; save_state(app.main_world, s)
    app.repo.commit_main("pause"); app.repo.tag_prompt(2); app.repo.push_prompt(2)
    head, paused = app.repo.head(), load_state(app.main_world).paused
    refusals = []

    def population(files, kwargs):
        last = kwargs["messages"][-1]["content"]
        if isinstance(last, list) and last and last[0].get("type") == "tool_result":
            refusals.append(str(last[0]["content"]))
        path = "population/karth-city.md"
        entry = {"path": path, "content": read_text(app.main_world / path) + "\nA new sentence.\n"}
        return [response(tool("write_files", {"files": [entry]}, "w1"), stop="tool_use"),
                response(text_block(report_text(report="Not recorded.")))]
    app.client = FakeClient(scripted_agent({**quiet_all(), "population": population, **chron_defaults(),
        "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    o = run_explore(app, "What do people eat in Karth City?", lambda q: "")
    assert o.prompt is None and app.repo.head() == head
    assert any("A step is paused" in r for r in refusals)
    assert "A new sentence." not in read_text(app.main_world / "population/karth-city.md")
    assert load_state(app.main_world).paused == paused
    assert first_brief(app.client, "population")["paused"] is True
    assert payload_of(chron_calls(app.client, "explore_route")[0])["paused"] is True
    assert payload_of(chron_calls(app.client, "explore_answer")[0])["paused"] is True


def test_explore_revision_then_clean_audit_succeeds(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "population": adds_detail(app.main_world),
        **chron_defaults(), "continuity": bad_then_clean(), "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    o = run_explore(app, "What do people eat in Karth City?", lambda q: "")
    assert o.prompt == 2 and 2 in app.repo.live_prompts()
    assert len(audits(app.client)) == 2 and len(revisions(app.client)) >= 1
    assert "audit 1: r1" in read_text(app.main_world / "ticks/P-0002-explore.md")


def test_failed_explore_resets_and_says_so(app):
    head = app.repo.head()
    app.client = FakeClient(scripted_agent({**quiet_all(), "population": adds_detail(app.main_world),
        **chron_defaults(), "continuity": continuity_with(audit=BAD_AUDIT),
        "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    o = run_explore(app, "What do people eat in Karth City?", lambda q: "")
    assert o.answer == COULD_NOT_ANSWER and o.prompt is None
    assert app.repo.head() == head and app.repo.live_prompts() == [1]
    assert len(audits(app.client)) == 2 and not chron_calls(app.client, "explore_answer")


def test_stopped_in_explore_resets_and_reraises(app):
    head = app.repo.head()

    def population(files, kwargs):
        app.stop.set()
        return quiet_with()(files, kwargs)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(), "population": population,
        "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    with pytest.raises(Stopped):
        run_explore(app, "What do people eat?", lambda q: "")
    assert app.repo.head() == head and app.repo.live_prompts() == [1]


def test_explore_answer_gets_the_tone_guideline(app):
    from dataclasses import replace
    app.cfg = replace(app.cfg, tone="other", tone_note="Speak like an old farmer.")
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "population": answering("People eat barley."), "chronicler:explore_route": routes(ROUTE_POPULATION)}))
    run_explore(app, "What do people eat?", lambda q: "")
    content = chron_calls(app.client, "explore_answer")[0]["messages"][0]["content"]
    content = content if isinstance(content, str) else content[0]["text"]
    assert content.startswith("Tone guideline:") and "Speak like an old farmer." in content


def test_tick_state_round_trips_mode_and_question(app):
    from chronicler.calendar import Calendar
    from chronicler.tick import TickState, _world_yaml, zero_pass_state
    ts = zero_pass_state(app, Calendar.from_world(_world_yaml(app.main_world)), 2, [], ["population"])
    ts.mode, ts.question, ts.read_only, ts.answers = "explore", "Why?", True, [{"role": "population", "answer": "x"}]
    back = TickState.from_dict(ts.to_dict())
    assert (back.mode, back.question) == ("explore", "Why?")
    assert back.read_only is False and back.answers == [] and "answers" not in ts.to_dict()
