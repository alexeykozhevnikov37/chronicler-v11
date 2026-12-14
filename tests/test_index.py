import pytest
from chronicler.index import *
from chronicler.entity import load_entity, dump_entity
from chronicler.textio import write_text

def end(world, path):
    e = load_entity(world / path, path); e.status = "ended"; e.fate = "Fell."; e.ongoing = []
    write_text(world / path, dump_entity(e))

def test_build_and_find(world):
    ix = build_index(world)
    assert ix.active["karth"].owner == "factions" and ix.active["karth"].path == "factions/karth.md"
    assert ix.find("the grain kingdom")[0].id == "karth"
    assert {r.id for r in ix.owned_by("factions")} == {"karth", "velm"}
    write_index(world, ix)
    assert read_index(world).active.keys() == ix.active.keys()

def test_broken_file_is_reported(world):
    write_text(world / "factions" / "bad.md", "---\nid: [x\n---\n")
    ix = build_index(world)
    assert "bad" not in ix.active and any("factions/bad.md" in e for e in ix.errors)

def test_sweep_blocked_then_archived_then_restored(world):
    end(world, "population/karth-city.md")
    moved, unlinks = archive_sweep(world, build_index(world))
    assert moved == [] and unlinks == [("factions", "karth", "karth-city")]
    end(world, "factions/velm.md")
    moved, _ = archive_sweep(world, build_index(world))
    assert moved == ["velm"] and (world / "_archive" / "factions" / "velm.md").exists()
    ix = build_index(world)
    assert "velm" not in ix.active and ix.tombstones["velm"].fate == "Fell."
    assert ix.find("velm")[0].id == "velm"
    assert restore(world, ix, "velm") == "factions/velm.md"
    assert build_index(world).active["velm"].status == "active"
    with pytest.raises(KeyError):
        restore(world, ix, "nobody")

def test_index_roundtrip_keeps_tombstones_and_errors(world):
    end(world, "factions/velm.md")
    archive_sweep(world, build_index(world))
    write_text(world / "factions" / "bad.md", "---\nid: [x\n---\n")
    ix = build_index(world)
    write_index(world, ix)
    back = read_index(world)
    assert back.tombstones == ix.tombstones and back.active == ix.active
    assert back.errors == ix.errors and back.errors
