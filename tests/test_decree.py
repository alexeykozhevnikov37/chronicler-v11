from dataclasses import replace

import pytest

from chronicler.calendar import Calendar, Span, parse_date
from chronicler.decree import Decree, decree_cap_lines, mandatory_item, validate_decree
from chronicler.state import load_state
from chronicler.step import StepError, run_intervention
from chronicler.textio import read_text
from chronicler.tick import _world_yaml
from tests.fakes import (FakeClient, brief_of, first_brief, is_first_turn, quiet_all, response, role_of,
                         scripted_agent)


def test_timed_decree_lives_for_its_tick(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    d = Decree("Karth bans the export of grain.", "timed", "130-01-01", ["karth"])
    r = run_intervention(app, Span(years=40), [(d, [])])
    tick1 = [brief_of(c) for c in app.client.calls if is_first_turn(c) and role_of(c) != "continuity"]
    assert len(tick1) == 7
    assert all(b["mandatory"][0]["id"] == "D-1" and b["mandatory"][0]["kind"] == "timed" for b in tick1)
    assert [c for c in app.client.calls if role_of(c) == "continuity" and brief_of(c)["mode"] == "preflight"] == []
    assert r.tick.period.end == parse_date("140-01-01") and load_state(app.main_world).counters["decree"] == 2
    assert "\n".join(app.repo.subjects("P-0001..P-0002")).count("| decrees D-1") == 1


def test_replaces_go_into_the_item(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_intervention(app, Span(years=1), [(Decree("Tithes end.", "permanent", None, ["karth"]), ["c-1", "d-1"])])
    assert first_brief(app.client, "economy")["mandatory"][0]["replaces"] == ["c-1", "d-1"]


def test_zero_span_refused(app):
    head = app.repo.head()
    with pytest.raises(StepError):
        run_intervention(app, Span(), [(Decree("Velm swears fealty.", "instant", None, ["velm"]), [])])
    assert app.repo.head() == head


def test_invalid_decree_refused_before_any_call(app):
    head = app.repo.head()
    app.client = FakeClient(scripted_agent(quiet_all()))
    with pytest.raises(StepError, match="empty"):
        run_intervention(app, Span(years=1), [(Decree(" ", "instant", None, []), [])])
    assert app.client.calls == [] and app.repo.head() == head


def test_failed_tick_abandons_decree_and_note(app):
    from chronicler.notes import NoteChange
    head = app.repo.head()
    app.client = FakeClient(scripted_agent({**quiet_all(), "factions": lambda f, kw: [response(stop="refusal")]}))
    with pytest.raises(StepError, match="Factions failed"):
        run_intervention(app, Span(years=1),
                         [(Decree("Velm swears.", "instant", None, ["velm"]), [])],
                         note=NoteChange("- [n-01] Be brief. (source: P-0002)\n", "Noted."))
    assert app.repo.head() == head and app.repo.live_prompts() == [1]
    assert load_state(app.main_world).counters["decree"] == 1
    assert read_text(app.main_world / "world_notes.md") == ""


def test_validate_decree_and_helpers(app):
    wy = _world_yaml(app.main_world)
    cal, today = Calendar.from_world(wy), parse_date("100-01-01")
    v = lambda d: validate_decree(d, cal, today)  # noqa: E731
    assert v(Decree("x", "timed", "130-01-01", [])) == []
    assert v(Decree("x", "timed", None, []))
    assert v(Decree("x", "timed", "100-01-01", []))
    assert v(Decree("x", "timed", "130-13-01", []))
    assert v(Decree("x", "instant", "130-01-01", []))
    assert v(Decree("x", "bogus", None, []))
    assert v(Decree(" ", "instant", None, []))
    assert decree_cap_lines(app.main_world, app.cfg.limits) == []
    assert [l.id for l in decree_cap_lines(app.main_world, replace(app.cfg.limits, canon_decrees=1))] == ["d-1"]
    assert mandatory_item("D-1", "instant", "t", ["a"]) == {
        "id": "D-1", "kind": "instant", "text": "t", "about": ["a"], "until": None,
        "boundary": None, "replaces": []}


def test_audit_sees_mandatory_item(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    run_intervention(app, Span(years=1), [(Decree("Velm swears fealty.", "instant", None, ["velm"]), [])])
    audit = first_brief(app.client, "continuity")
    assert audit["mode"] == "audit"
    assert [(m["id"], m["text"], m["kind"]) for m in audit["mandatory"]] == [
        ("D-1", "Velm swears fealty.", "instant")]
