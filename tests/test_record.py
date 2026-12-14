from chronicler.calendar import Period, WorldDate
from chronicler.record import (CallRecord, PassRecord, ids_in, last_reads, read_recent,
                               render_record, write_record)
from chronicler.runner import Usage
from chronicler.tools import ReadEntry


def test_round_trip_frontmatter(world):
    rec = PassRecord(4, Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1)), "", "", [
        CallRecord("T4-1-factions", "factions", "tick", {"mode": "tick"}, ["world.yaml"],
                   [ReadEntry("population/karth-city.md", "foreign")], ["factions/karth.md"],
                   {"log": "ok"}, ["factions/karth.md"], Usage(1, 2, 3, 4), 2)],
        changed=["karth"], ended=["velm"])
    assert write_record(world, rec) == "ticks/0004.md"
    got = read_recent(world, 5, 3)
    assert got[0]["tick"] == 4 and got[0]["reads"] == {"factions": ["population/karth-city.md"]}
    assert got[0]["period"] == {"start": "100-01-01", "end": "110-01-01"}
    text = (world / "ticks/0004.md").read_text(encoding="utf-8")
    for h in ("## T4-1-factions", "### Read log", "## Reads", "## Verdict"):
        assert h in text
    assert text.endswith("\n")


def test_recent_helpers(world):
    for t, ch, en in ((1, ["a"], []), (2, ["b"], ["x"]), (3, ["c"], [])):
        write_record(world, PassRecord(t, Period(WorldDate(100, 1, 1), WorldDate(101, 1, 1)), "", "", [], ch, en))
    (world / "ticks/0002.md").write_text("---\n: bad\n---\n", encoding="utf-8")
    r = read_recent(world, 4, 5)
    assert [x["tick"] for x in r] == [3, 1]
    assert ids_in(r, "changed", 1) == {"c"} and last_reads(r, "economy") == []


def test_unusable_frontmatter_is_skipped(world):
    for t, text in ((1, "no frontmatter\n"), (2, "---\n- a\n- b\n---\n"), (3, "---\nnever closed\n")):
        (world / f"ticks/{t:04d}.md").parent.mkdir(exist_ok=True)
        (world / f"ticks/{t:04d}.md").write_text(text, encoding="utf-8")
    assert read_recent(world, 4, 5) == []


def _call(name, role, reads):
    return CallRecord(name, role, "tick", {"mode": "tick"}, [], [ReadEntry(p, "foreign") for p in reads],
                      [], {"log": "ok"}, [], Usage(0, 0, 0, 0), 1)


def test_resumed_record_merges(world):
    p = Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1))
    a = PassRecord(1, p, "", "", [_call("T1-1-factions", "factions", ["population/karth-city.md"])],
                   changed=["karth"], paused=True)
    write_record(world, a)
    b = PassRecord(1, p, "", "", [_call("T1-2-economy", "economy", ["factions/velm.md"])],
                   changed=["velm"], verdict={"result": "pass"})
    write_record(world, b, resume=True)
    fm = read_recent(world, 2, 1)[0]
    assert fm["calls"] == 2 and fm["changed"] == ["karth", "velm"] and fm["paused"] is False
    assert fm["reads"] == {"factions": ["population/karth-city.md"], "economy": ["factions/velm.md"]}
    text = (world / "ticks/0001.md").read_text(encoding="utf-8")
    assert text.count("# Tick 1") == 2 and "# Tick 1, resumed" in text and "result: pass" in text


def test_named_record(world):
    rec = PassRecord(0, Period(WorldDate(99, 12, 30), WorldDate(100, 1, 1)), "", "", [],
                     name="ticks/P-0004-decree.md")
    assert write_record(world, rec) == "ticks/P-0004-decree.md"
    assert (world / "ticks/P-0004-decree.md").read_text(encoding="utf-8").count("# Pass P-0004-decree") == 1


def test_record_moves_and_timing(world):
    p = Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1))
    rec = PassRecord(1, p, "", "", [_call("T1-1-factions", "factions", [])],
                     moves={"archived": ["old"], "revived": [], "restored": ["velm"]},
                     chronicler=[{"call": "end_of_tick", "started": "x", "seconds": 1.0,
                                  "usage": {"input": 1, "output": 2}}])
    text = render_record(rec)
    assert "## App moves" in text and "restored" in text and "## Chronicler calls" in text
    assert "started " in text and " s, model " in text


def test_debug_entry_carries_dossier_and_failed_reads():
    from chronicler.record import CallRecord, debug_entry
    from chronicler.runner import Usage
    from chronicler.tools import FailedRead
    rec = CallRecord(name="n", role="factions", mode="tick",
                     brief={"dossier": {"own": [{"path": "factions/a.md", "reason": "ongoing"}],
                                        "foreign": {"summaries": [], "paths": ["population/b.md"]}}},
                     minimal=[], reads=[], written=[], report=None, merged=[], usage=Usage(), turns=1,
                     failed_reads=[FailedRead("x.md", "gone")])
    e = debug_entry(rec)
    assert e["dossier"] == [{"path": "factions/a.md", "reason": "ongoing"}]
    assert e["foreign"] == ["population/b.md"] and e["failed_reads"] == [{"path": "x.md", "reason": "gone"}]
    rec.brief = {"mode": "audit"}
    e = debug_entry(rec)
    assert e["dossier"] == [] and e["foreign"] == []


def test_debug_entry_carries_tools():
    from chronicler.record import CallRecord, debug_entry
    from chronicler.runner import Usage
    base = dict(name="n", role="factions", mode="tick", brief={}, minimal=[], reads=[], written=[], report=None,
                merged=[], usage=Usage(), turns=1)
    assert debug_entry(CallRecord(**base, tools={"read_files": 2}))["tools"] == {"read_files": 2}
    assert debug_entry(CallRecord(**base))["tools"] == {}
