import pytest
from chronicler.inbox import *
from chronicler.config import Limits

def add(ib, tick, frm, to):
    return ib.add(tick, frm, to, "effect", ["karth"], "101-01-01", "T1-4-conflict", "do it")

def test_ids_routing_answers(world):
    ib = load_inbox(world)
    a = add(ib, 1, "conflict", "factions"); b = add(ib, 1, "conflict", "population")
    assert (a.id, b.id) == ("req-T1-1", "req-T1-2")
    with pytest.raises(ValueError):
        add(ib, 1, "population", "factions")       # later agent
    with pytest.raises(ValueError):
        add(ib, 1, "conflict", "continuity")
    ib.add(1, "schedule", "environment", "due", [], "101-01-01", "sched", "comet")
    assert [i.id for i in ib.pending_for("factions")] == ["req-T1-1"]
    ib.answer("req-T1-1", "done", "applied"); save_inbox(world, ib)
    assert [i.id for i in load_inbox(world).items] == ["req-T1-2", "req-T1-3"]

def test_raised_in_and_overdue(world):
    ib = load_inbox(world)
    a = add(ib, 4, "conflict", "factions"); b = add(ib, 4, "conflict", "economy")
    add(ib, 4, "conflict", "population"); add(ib, 3, "conflict", "factions")
    ib.answer(b.id, "done", "ok")
    assert [i.id for i in ib.raised_in(4, ["factions", "economy"])] == [a.id]
    assert ib.raised_in(4, []) == [] and ib.raised_in(5, ["factions"]) == []
    kinds = Inbox()
    due = kinds.add(4, "schedule", "factions", "due", [], "101-01-01", "schedule", "comet")
    assert kinds.raised_in(4, ["factions"]) == [] and due.kind == "due"
    ib = load_inbox(world)
    add(ib, 4, "conflict", "factions"); add(ib, 4, "conflict", "factions")
    assert ib.overdue(tick=6, limits=Limits()) == [] and len(ib.overdue(tick=7, limits=Limits())) == 2

def test_extras(world):
    ib = load_inbox(world)
    add(ib, 2, "conflict", "factions"); x = add(ib, 2, "conflict", "factions")
    ib.answer(x.id, "rejected", "no"); save_inbox(world, ib)
    ib = load_inbox(world)
    assert add(ib, 2, "conflict", "economy").id == "req-T2-2"   # never collides
    assert ib.items[0].from_ == "conflict" and ib.items[0].created_tick == 2
    with pytest.raises(ValueError):
        ib.add(1, "conflict", "factions", "bogus", [], "1-01-01", "s", "t")
    with pytest.raises(ValueError):
        ib.answer("req-T2-1", "maybe", "")
    with pytest.raises(KeyError):
        ib.answer("nope", "done", "")


def test_violation_kind():
    ib = Inbox()
    it = ib.add(2, "continuity", "economy", "violation", ["karth"], "110-01-01", "audit-T2", "Fix it.")
    assert it.kind == "violation" and ib.pending_for("economy") == [it]
    with pytest.raises(ValueError):
        ib.add(2, "factions", "economy", "violation", [], "110-01-01", "x", "t")
    with pytest.raises(ValueError):
        ib.add(2, "continuity", "continuity", "violation", [], "110-01-01", "x", "t")


def test_load_inbox_missing_file_is_empty(tmp_path):
    assert load_inbox(tmp_path).items == []
