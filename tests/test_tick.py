from dataclasses import replace

import pytest

from chronicler.calendar import Span
from chronicler.entity import dump_entity, load_entity
from chronicler.inbox import load_inbox
from chronicler.record import read_recent
from chronicler.roles import DOMAIN_ROLES, ROLES
from chronicler.state import load_state
from chronicler.textio import dump_yaml, load_yaml, read_text, write_text
from chronicler.step import StepError, run_step
from tests.fakes import (FakeClient, brief_of, first_brief, first_user_text, is_first_turn, quiet_all,
                         quiet_with, role_of, scripted_agent)


def _magic(app, magic):
    wy = app.main_world / "world.yaml"
    data = load_yaml(read_text(wy))
    data["magic"] = magic
    write_text(wy, dump_yaml(data))
    _publish(app)
    return app


def _publish(app):
    repo = app.repo
    repo.commit_main("test: change the world")
    n = repo.next_prompt()
    repo.tag_prompt(n)
    repo.push_prompt(n)


@pytest.fixture
def app_no_magic(app):
    return _magic(app, "none")


def _edit(app, rel, fn):
    p = app.main_world / rel
    e = load_entity(p, rel)
    fn(e)
    write_text(p, dump_entity(e))


def end_entity(app, id_):
    def f(e):
        e.status, e.fate, e.ongoing = "ended", "fell", []
    _edit(app, f"factions/{id_}.md", f)
    _publish(app)


def link(app, a, b):
    _edit(app, f"factions/{a}.md", lambda e: e.links.append({"to": b, "rel": "rival", "since": "99-01-01"}))
    _publish(app)


def test_one_step_one_tick(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    r = run_step(app, Span(years=10))
    roles = [role_of(c) for c in app.client.calls if is_first_turn(c)]
    assert roles == [*DOMAIN_ROLES, "continuity"]
    assert r.prompt == 2 and app.repo.live_prompts()[-1] == 2 and r.date == "110-01-01"
    st = load_state(app.main_world)
    assert st.date == "110-01-01" and st.counters["tick"] == 2
    assert read_recent(app.main_world, 2, 1)[0]["tick"] == 1
    subjects = app.repo.subjects()
    assert "[testia] T1 110-01-01 | start" in subjects
    assert subjects[0] == "[testia] P2 110-01-01 | end of step"
    assert subjects[1] == "[testia] T1 110-01-01 | end of tick"


def _no_calls(app):
    """Tick-boundary and start-phase tests need no agent calls."""
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, calls_per_tick=0))


def test_magic_none_skips_arcana(app_no_magic):
    app_no_magic.client = FakeClient(scripted_agent(quiet_all()))
    run_step(app_no_magic, Span(years=1))
    assert "arcana" not in [role_of(c) for c in app_no_magic.client.calls]


def test_later_agent_dossier_follows_earlier_reports(app):
    for i in range(30):   # older files in another region: only the report brings karth-city in
        write_text(app.main_world / "population" / f"p{i:02d}.md",
                   f"---\nid: p{i:02d}\nname: P{i}\ntype: city\nstatus: active\nregion: highlands\n"
                   f"summary: s\nlinks: []\nrefs: []\nongoing: []\nas_of: {50 + i}-01-01\n---\nb\n")
    _publish(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), "environment": quiet_with(
        headline="The river Karth floods.", entities=["karth-city"])}))
    run_step(app, Span(years=10))
    own = first_brief(app.client, "population")["dossier"]["own"]
    assert {"path": "population/karth-city.md", "reason": "region lowlands"} in own


def test_own_last_report_feeds_the_next_dossier(app):
    app.client = FakeClient(scripted_agent({**quiet_all(), "factions": quiet_with(entities=["velm"])}))
    run_step(app, Span(years=5))
    # No file counts as changed recently in tick 2, so only the report can bring velm in by a rule.
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, recent_change_ticks=0))
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_step(app, Span(years=5))
    own = first_brief(app.client, "factions")["dossier"]["own"]
    assert {"path": "factions/velm.md", "reason": "listed in a report"} in own


def test_request_and_due_cross_ticks(app):
    def tick_one(brief):
        return brief["period"]["to"] == "105-01-01"

    def conflict(files, kw):
        if tick_one(brief_of(kw)):
            return quiet_with(inbox_out=[{"to": "factions", "kind": "effect", "about": ["karth"],
                                          "when": "103-01-01", "text": "Raise levies."}])(files, kw)
        return quiet_with()(files, kw)

    def economy(files, kw):
        if tick_one(brief_of(kw)):
            return quiet_with(schedule=[{"date": "106-01-01", "about": ["karth"], "what": "Harvest tally."}])(files, kw)
        return quiet_with()(files, kw)

    def factions(files, kw):
        if tick_one(brief_of(kw)):
            return quiet_with()(files, kw)
        return quiet_with(inbox_done=[{"id": "req-T1-1", "result": "done", "note": ""}])(files, kw)

    app.client = FakeClient(scripted_agent({**quiet_all(), "conflict": conflict, "economy": economy,
                                            "factions": factions}))
    run_step(app, Span(years=5))
    run_step(app, Span(years=5))
    assert "req-T1-1" in first_user_text(app.client, "factions", tick=2)
    assert "kind: due" in first_user_text(app.client, "economy", tick=2)
    assert load_inbox(app.main_world).pending_for("factions") == []


def test_unlink_not_duplicated(app):
    _no_calls(app)
    end_entity(app, "velm")
    link(app, "karth", "velm")
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_step(app, Span(years=10))
    run_step(app, Span(years=10))
    items = [i for i in load_inbox(app.main_world).items if i.kind == "unlink"]
    assert len(items) == 1 and items[0].about == ["karth", "velm"]


def test_ceiling_and_refusals(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, calls_per_tick=3))
    app.client = FakeClient(scripted_agent(quiet_all()))
    rec = run_step(app, Span(years=1)).tick
    assert [c.role for c in rec.calls] == [*DOMAIN_ROLES[:2], "continuity"]
    assert rec.notes == ["call ceiling of 3 reached; agents from population on did not run"]
    head = app.repo.head()
    with pytest.raises(StepError, match="The time span is too long"):
        run_step(app, Span(years=1000001))
    with pytest.raises(StepError):
        run_step(app, Span())
    assert app.repo.head() == head


def test_end_tick_ended_ids_are_sorted(app):
    from chronicler.calendar import Calendar, Period, parse_date
    from chronicler.tick import end_tick, make_ctx, start_tick
    _no_calls(app)
    cal = Calendar.from_world(load_yaml(read_text(app.main_world / "world.yaml")))
    ts = start_tick(app, cal, Period(parse_date("100-01-01"), parse_date("105-01-01")), [])
    assert "karth" in ts.start_active and "velm" in ts.start_active
    ts.start_active = ["velm", "karth"]
    end_entity(app, "velm")
    end_entity(app, "karth")
    rec = end_tick(app, cal, ts, make_ctx(app, cal, ts))
    assert rec.ended == ["karth", "velm"]


def test_world_without_inbox_runs_a_step(app):
    (app.main_world / "inbox.yaml").unlink()
    _publish(app)
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_step(app, Span(years=10))
    assert load_state(app.main_world).counters["tick"] == 2
