from chronicler.calendar import Span
from chronicler.entity import dump_entity, load_entity
from chronicler.index import archive_sweep, build_index, write_index
from chronicler.inbox import load_inbox
from chronicler.roles import DOMAIN_ROLES
from chronicler.textio import write_text
from chronicler.step import run_step
from chronicler.tick import TickState
from tests.fakes import (FakeClient, brief_of, continuity_with, quiet_all, quiet_with,
                         revision_refuses, role_of, scripted_agent)
from tests.test_tick import _publish


def archive_entity(app, id_, sweep=True):
    """Ends the entity; with `sweep` it is archived at once, otherwise the next tick archives it."""
    world = app.main_world
    path = next(r.path for r in build_index(world).active.values() if r.id == id_)
    e = load_entity(world / path, path)
    e.status, e.fate, e.ongoing = "ended", "fell", []
    write_text(world / path, dump_entity(e))
    if sweep:
        archive_sweep(world, build_index(world))
        write_index(world, build_index(world))
    _publish(app)


def test_audit_last_with_packet(app):
    app.client = FakeClient(scripted_agent(quiet_all()))
    rec = run_step(app, Span(years=10)).tick
    assert rec.calls[-1].role == "continuity" and rec.verdict["result"] == "pass"
    b = brief_of([c for c in app.client.calls if role_of(c) == "continuity"][0])
    assert b["mode"] == "audit" and [c["role"] for c in b["calls"]] == list(DOMAIN_ROLES)
    assert "findings" in b and "world_notes" in b


def test_violations_revised_and_carried(app):
    v = lambda a, f: {"agent": a, "file": f, "rule": "c-1", "stands": "Grain.", "fix": "Say grain."}
    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": continuity_with(audit={"violations": [
        v("factions", "factions/karth.md"), v("economy", "canon/general.md"),
        v("population", "factions/velm.md"), v("conflict", "conflicts/border-feud.md")]})}))
    rec = run_step(app, Span(years=10)).tick
    rev = [c for c in rec.calls if c.mode == "revision"]
    assert [c.role for c in rev] == ["factions", "economy", "population"]
    assert rev[0].brief["dossier"]["own"] == [{"path": "factions/karth.md", "reason": "violation"}]
    assert rev[1].brief["dossier"]["own"] == [] and rev[2].brief["dossier"]["own"] == []
    items = [i for i in load_inbox(app.main_world).items if i.kind == "violation"]
    assert [(i.to, i.about) for i in items] == [("conflict", ["border-feud"])]


def test_failed_revision_is_carried(app):
    app.client = FakeClient(scripted_agent({**quiet_all(),
        "continuity": continuity_with(audit={"violations": [{"agent": "economy", "file": "economy/x.md",
                                                             "rule": "r", "stands": "s", "fix": "f"}]}),
        "economy": revision_refuses(quiet_with())}))
    run_step(app, Span(years=10))
    assert [i.to for i in load_inbox(app.main_world).items if i.kind == "violation"] == ["economy"]


def test_revival_restored_next_tick(app):
    archive_entity(app, "velm")
    revive = continuity_with(audit={"revivals": [{"id": "velm", "approved": True, "reason": "returns"}]})
    passes = continuity_with()

    def continuity(files, kwargs):   # velm is a tombstone only in the first step
        return (passes if (app.main_world / "factions/velm.md").exists() else revive)(files, kwargs)

    app.client = FakeClient(scripted_agent({**quiet_all(), "continuity": continuity}))
    r = run_step(app, Span(years=10))
    assert r.tick.revivals == ["velm"] and not (app.main_world / "factions/velm.md").exists()
    assert r.tick.moves["revived"] == ["velm"] and r.tick.moves["restored"] == []
    assert app.call_log[-1] == {"kind": "moves", "archived": [], "revived": ["velm"], "restored": []}
    assert "revived: velm" in (app.main_world / "ticks/0001.md").read_text(encoding="utf-8")
    r = run_step(app, Span(years=10))
    assert (app.main_world / "factions/velm.md").exists()
    assert r.tick.moves["restored"] == ["velm"]
    assert app.call_log[-1]["kind"] == "moves" and app.call_log[-1]["restored"] == ["velm"]


def test_moves_archived_and_chronicler_calls(app):
    archive_entity(app, "velm", sweep=False)
    entry = {"kind": "chronicler", "call": "during", "started": "x", "seconds": 1.0,
             "usage": {"input": 1, "output": 1}}
    app.progress = lambda e: app.call_log.append(entry) if entry not in app.call_log else None
    app.client = FakeClient(scripted_agent(quiet_all()))
    r = run_step(app, Span(years=10))
    assert r.tick.moves["archived"] == ["velm"]
    assert r.tick.chronicler == [{"call": "during", "started": "x", "seconds": 1.0,
                                      "usage": {"input": 1, "output": 1}}]


def test_tickstate_moves_round_trip_and_default():
    from chronicler.calendar import Period, WorldDate
    ts = TickState(1, "T1", Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1)), False, [], [], [], 0,
                   [], None, [], [], None, [], moves={"archived": ["a"], "revived": ["b"], "restored": []})
    d = ts.to_dict()
    assert TickState.from_dict(d).moves == ts.moves
    del d["moves"]
    assert TickState.from_dict(d).moves == {"archived": [], "revived": [], "restored": []}
