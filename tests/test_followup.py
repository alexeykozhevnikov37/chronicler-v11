from chronicler.calendar import Period, Span, WorldDate
from chronicler.inbox import load_inbox
from chronicler.narrate import wire
from chronicler.textio import dump_yaml, load_yaml
from chronicler.step import run_step
from chronicler.tick import TickState
from tests.fakes import (FakeClient, brief_of, chron_defaults, chron_json, is_first_turn, kind_of,
                         payload_of, quiet_all, quiet_with, role_of, scripted_agent)


def chosen(*answers):
    """A followups script: the id lists as the answers of the successive turns of one call."""
    return lambda kwargs: [chron_json({"apply_now": list(ids), "reason": "test"}) for ids in answers]


def to(role, text="Do it.", about=()):
    return {"to": role, "kind": "effect", "about": list(about), "when": "105-01-01", "text": text}


def choice_calls(client):
    return [c for c in client.calls if role_of(c) == "chronicler" and kind_of(c) == "followups"]


def revisions(rec):
    return [c.role for c in rec.calls if c.mode == "revision"]


def test_chosen_request_is_applied_in_the_same_tick(app):  # noqa: F811
    wire(app)
    answered = {"inbox_done": [{"id": "req-T1-1", "result": "done", "note": ""}]}

    def population(files, kwargs):
        return (quiet_with(**answered) if "revision" in brief_of(kwargs) else quiet_with())(files, kwargs)

    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(), "population": population,
        "conflict": quiet_with(inbox_out=[to("population", "Velm is destroyed.", ["velm"])]),
        "chronicler:followups": chosen(["req-T1-1"])}))
    run_step(app, Span(years=10))
    firsts = [c for c in app.client.calls if is_first_turn(c) and role_of(c) == "population"]
    assert len(firsts) == 2 and "req-T1-1" in firsts[1]["messages"][0]["content"]
    assert brief_of(firsts[1])["inbox"][0]["id"] == "req-T1-1" and "urgent" not in brief_of(firsts[1])["inbox"][0]
    assert load_inbox(app.main_world).pending_for("population") == []
    asked = payload_of(choice_calls(app.client)[0])
    assert asked["requests"][0]["id"] == "req-T1-1" and asked["requests"][0]["from"] == "conflict"
    assert asked["limit"] == app.cfg.limits.followups_per_tick
    assert {h["role"] for h in asked["headlines"]} >= {"population", "conflict"}


def test_request_not_chosen_waits(app):  # noqa: F811
    wire(app)
    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(),
        "conflict": quiet_with(inbox_out=[to("population", "Velm is destroyed.")]),
        "chronicler:followups": chosen([])}))
    rec = run_step(app, Span(years=1)).tick
    assert revisions(rec) == [] and len(choice_calls(app.client)) == 1
    assert [i.id for i in load_inbox(app.main_world).pending_for("population")] == ["req-T1-1"]
    run_step(app, Span(years=1))
    firsts = [c for c in app.client.calls if is_first_turn(c) and role_of(c) == "population"]
    assert "req-T1-1" in [i["id"] for i in brief_of(firsts[-1])["inbox"]]


def test_no_request_no_choice_call(app):  # noqa: F811
    wire(app)
    app.client = FakeClient(scripted_agent({**chron_defaults(), **quiet_all()}))
    rec = run_step(app, Span(years=1)).tick
    assert choice_calls(app.client) == [] and revisions(rec) == []


def test_one_call_per_agent_and_the_cap(app):  # noqa: F811
    wire(app)
    out = [to(r, f"to {r} {n}") for r in ("environment", "population", "economy", "factions") for n in (1, 2)]
    ids = [f"req-T1-{n}" for n in range(1, 9)]
    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(), "conflict": quiet_with(inbox_out=out),
        "chronicler:followups": chosen(ids)}))
    rec = run_step(app, Span(years=1)).tick
    assert revisions(rec) == ["environment", "population", "economy"]
    assert app.cfg.limits.followups_per_tick == 3
    env = [c for c in app.client.calls if is_first_turn(c) and role_of(c) == "environment"][-1]
    assert [i["id"] for i in brief_of(env)["inbox"]] == ["req-T1-1", "req-T1-2"]
    assert len(brief_of(env)["revision"]) == 2
    waiting = [i.id for i in load_inbox(app.main_world).pending_for("factions")]
    assert waiting == ["req-T1-7", "req-T1-8"]    # beyond the cap: still pending, for the next tick


def test_choice_must_come_from_the_offered_requests(app):  # noqa: F811
    wire(app)
    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(),
        "conflict": quiet_with(inbox_out=[to("population", "Velm is destroyed.")]),
        "chronicler:followups": chosen(["req-T9-9"], ["req-T1-1"])}))
    rec = run_step(app, Span(years=1)).tick
    assert revisions(rec) == ["population"]
    assert len(choice_calls(app.client)) == 2     # one call, the first answer sent back once
    assert "req-T9-9" in choice_calls(app.client)[1]["messages"][-1]["content"]


def test_a_repeated_id_is_sent_back(app):  # noqa: F811
    wire(app)
    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(),
        "conflict": quiet_with(inbox_out=[to("population", "Velm is destroyed.")]),
        "chronicler:followups": chosen(["req-T1-1", "req-T1-1"], ["req-T1-1"])}))
    rec = run_step(app, Span(years=1)).tick
    assert revisions(rec) == ["population"]
    assert "twice" in choice_calls(app.client)[1]["messages"][-1]["content"]


def test_requests_of_a_second_call_wait(app):  # noqa: F811
    wire(app)

    def factions(files, kwargs):
        revised = "revision" in brief_of(kwargs)
        return quiet_with(inbox_out=[to("population", "Feed the city.")] if revised else [])(files, kwargs)

    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(), "factions": factions,
        "conflict": quiet_with(inbox_out=[to("factions", "Raise the walls.")]),
        "chronicler:followups": chosen(["req-T1-1"])}))
    rec = run_step(app, Span(years=1)).tick
    assert revisions(rec) == ["factions"] and len(choice_calls(app.client)) == 1
    filed = load_inbox(app.main_world).pending_for("population")
    assert [i.from_ for i in filed] == ["factions"] and filed[0].source.endswith("-factions")


def test_without_the_hook_nothing_is_called(app):  # noqa: F811
    assert app.followups is None
    app.client = FakeClient(scripted_agent({
        **chron_defaults(), **quiet_all(),
        "conflict": quiet_with(inbox_out=[to("population", "Velm is destroyed.")])}))
    rec = run_step(app, Span(years=1)).tick
    assert revisions(rec) == [] and choice_calls(app.client) == []


def test_tick_state_round_trip():
    ts = TickState(3, "T3", Period(WorldDate(100, 1, 1), WorldDate(105, 1, 1)), False, [{"id": "D-1"}],
                   ["environment", "economy"], ["environment"], 2, ["karth"],
                   "economy", [], [], None, [{"name": "T3-1-environment", "merged": []}], calls=[], agents_done=True, spent=5)
    d = load_yaml(dump_yaml(ts.to_dict()))
    assert TickState.from_dict(d) == ts


def test_ran_has_each_role_once_after_followup(app):  # noqa: F811
    from chronicler.calendar import Calendar, parse_date
    from chronicler.tick import make_ctx, run_agents, run_followups, start_tick
    from chronicler.textio import read_text
    wire(app)
    app.client = FakeClient(scripted_agent({**chron_defaults(), **quiet_all(), "conflict": quiet_with(
        inbox_out=[{"to": "factions", "kind": "effect", "about": [], "when": "105-01-01",
                    "text": "Raise the walls."}]),
        "chronicler:followups": chosen(["req-T1-1"])}))
    cal = Calendar.from_world(load_yaml(read_text(app.main_world / "world.yaml")))
    ts = start_tick(app, cal, Period(parse_date("100-01-01"), parse_date("105-01-01")), [])
    ctx = make_ctx(app, cal, ts)
    run_agents(app, cal, ts, ctx)
    run_followups(app, cal, ts, ctx)
    assert any(d["mode"] == "revision" for d in ts.done)
    assert len(ts.ran) == len(set(ts.ran)) and ts.ran == ctx.ran


def test_requests_already_offered_in_the_tick_are_not_offered_again(app):  # noqa: F811
    from chronicler.calendar import Calendar, parse_date
    from chronicler.tick import cut_before, make_ctx, run_agents, run_followups, start_tick
    from chronicler.textio import read_text
    wire(app)
    app.client = FakeClient(scripted_agent({**chron_defaults(), **quiet_all(), "conflict": quiet_with(
        inbox_out=[to("factions", "Raise the walls.")]),
        "chronicler:followups": chosen([])}))
    cal = Calendar.from_world(load_yaml(read_text(app.main_world / "world.yaml")))
    ts = start_tick(app, cal, Period(parse_date("100-01-01"), parse_date("105-01-01")), [])
    ctx = make_ctx(app, cal, ts)
    run_agents(app, cal, ts, ctx)
    run_followups(app, cal, ts, ctx)
    run_followups(app, cal, ts, ctx)     # a resumed tick reaches this point again
    assert len(choice_calls(app.client)) == 1
    restored = TickState.from_dict(load_yaml(dump_yaml(ts.to_dict())))
    assert restored.offered == ts.offered
    cut_before(ts, "conflict")           # a late trip re-runs the sender: its requests are new ones
    run_followups(app, cal, ts, ctx)
    assert len(choice_calls(app.client)) == 2


def test_late_trip_asks_the_choice_again_for_every_pending_request(app):  # noqa: F811
    from chronicler.calendar import Calendar, parse_date
    from chronicler.tick import cut_before, make_ctx, run_agents, run_followups, start_tick
    from chronicler.textio import read_text
    wire(app)
    app.client = FakeClient(scripted_agent({**chron_defaults(), **quiet_all(), "factions": quiet_with(
        inbox_out=[to("population", "Raise the walls.")]),
        "chronicler:followups": chosen([])}))
    cal = Calendar.from_world(load_yaml(read_text(app.main_world / "world.yaml")))
    ts = start_tick(app, cal, Period(parse_date("100-01-01"), parse_date("105-01-01")), [])
    ctx = make_ctx(app, cal, ts)
    run_agents(app, cal, ts, ctx)
    run_followups(app, cal, ts, ctx)
    assert len(choice_calls(app.client)) == 1 and ts.offered
    cut_before(ts, "conflict")           # the reset undoes every second call: the choice is made again
    assert ts.offered == []
    run_followups(app, cal, ts, ctx)
    assert len(choice_calls(app.client)) == 2
