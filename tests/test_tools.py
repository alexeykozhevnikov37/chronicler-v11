import os
from pathlib import Path

import pytest
from chronicler.tools import *
from chronicler.config import Limits

def box(world, role="factions", mode="tick", own=("factions/karth.md",)):
    return ToolBox(role, world, minimal_set(role, list(own), []), mode, Limits())

def files(*paths, content="x\n"):
    return [{"path": p, "content": content} for p in paths]

def test_minimal_set(world):
    m = minimal_set("factions", ["factions/karth.md"], ["population/karth-city.md"])
    assert m[:3] == ["world.yaml", "canon/general.md", "canon/factions.md"]
    assert "technology/conflicts.yaml" in m and m[-2:] == ["factions/karth.md", "population/karth-city.md"]
    assert minimal_set("continuity", [], [], ["factions"]) == [
        "world.yaml", "canon/general.md", "technology/general.yaml", "canon/factions.md", "technology/factions.yaml"]

def test_minimal_set_without_own_canon():
    m = minimal_set("population", [], [])
    assert "canon/general.md" in m and [p for p in m if p.startswith("canon/")] == ["canon/general.md"]
    c = minimal_set("continuity", [], [], ["population", "economy"])
    assert "canon/economy.md" in c and "canon/population.md" not in c


def test_reads_are_logged_once_beyond_minimal(world):
    b = box(world)
    out = b.read_necessary_files()
    assert "Karth" in out["factions/karth.md"] and out["technology/culture.yaml"] == ""
    b.read_files(["factions/karth.md"])
    assert b.read_log == []
    b.read_files(["factions/velm.md", "population/karth-city.md"]); b.read_files(["factions\\velm.md"])
    assert b.read_log == [ReadEntry("factions/velm.md", "own"), ReadEntry("population/karth-city.md", "foreign")]

def test_read_files_returns_dictionary_and_errors(world):
    b = box(world)
    out = b.read_files(["factions/karth.md", "factions/missing.md", "../../outside.txt", "state.yaml"])
    assert list(out["files"]) == ["factions/karth.md"] and "Karth" in out["files"]["factions/karth.md"]
    assert set(out["errors"]) == {"factions/missing.md", "../../outside.txt", "state.yaml"}
    assert [f.path for f in b.failed_reads] == ["factions/missing.md", "../../outside.txt", "state.yaml"]
    assert all(isinstance(f, FailedRead) and f.reason for f in b.failed_reads)

def test_read_files_logs_voluntary_reads_once(world):
    b = box(world)
    b.read_files(["factions/velm.md"]); b.read_files(["factions/velm.md"])
    assert len(b.read_log) == 1

def test_read_files_batch_limit(world):
    b = box(world)
    with pytest.raises(ToolError):
        b.read_files(["factions/karth.md"] * (Limits().tool_batch_files + 1))
    with pytest.raises(ToolError):
        b.read_files("factions/karth.md")

def test_read_and_write_refusals(world):
    b = box(world)
    for bad in ("../../outside.txt", "C:\\Windows\\win.ini", "/etc/passwd", "state.yaml", "factions/missing.md"):
        assert bad in b.read_files([bad])["errors"]
    for bad in ("population/karth-city.md", "world.yaml", "../x.md", "canon/factions.md"):
        with pytest.raises(ToolError):
            b.write_files(files(bad))
    assert b.written == [] and b.read_log == []

def test_write_files_is_all_or_nothing(world):
    b = box(world)
    with pytest.raises(ToolError, match="population/karth-city.md"):
        b.write_files(files("factions/good.md", "population/karth-city.md"))
    assert b.written == [] and not (world / "factions" / "good.md").exists()

def test_write_files_names_every_bad_entry(world):
    b = box(world)
    with pytest.raises(ToolError) as e:
        b.write_files(files("world.yaml", "factions/ok.md", "canon/factions.md"))
    assert "world.yaml" in str(e.value) and "canon/factions.md" in str(e.value) and "ok.md" not in str(e.value)

def test_write_files_rejects_duplicate_path_and_non_string_content(world):
    b = box(world)
    with pytest.raises(ToolError, match="twice"):
        b.write_files(files("factions/a.md", "factions/a.md"))
    with pytest.raises(ToolError, match="string"):
        b.write_files([{"path": "factions/a.md", "content": 5}])
    with pytest.raises(ToolError):
        b.write_files([{"path": "factions/a.md"}])
    with pytest.raises(ToolError):
        b.write_files(["factions/a.md"])
    with pytest.raises(ToolError):
        b.write_files({"path": "factions/a.md", "content": "x"})
    assert b.written == []

def test_write_files_explore_cap_counts_whole_batch(world):
    b = box(world, mode="explore")
    with pytest.raises(ToolError, match="5"):
        b.write_files(files(*[f"factions/n{i}.md" for i in range(6)]))
    assert b.written == []
    assert len(b.write_files(files(*[f"factions/n{i}.md" for i in range(5)]))) == 5
    b.write_files(files("factions/n0.md", content="again\n"))
    with pytest.raises(ToolError):
        b.write_files(files("factions/n9.md"))

def test_write_files_refused_in_preflight(world):
    with pytest.raises(ToolError):
        box(world, role="continuity", mode="preflight").write_files(files("canon/general.md"))

def test_tick_mode_batch_is_bounded_only_by_tool_batch_files(world):
    n = Limits().tool_batch_files
    b = box(world)
    assert len(b.write_files(files(*[f"factions/t{i}.md" for i in range(n)]))) == n
    with pytest.raises(ToolError):
        b.write_files(files(*[f"factions/u{i}.md" for i in range(n + 1)]))

def test_agent_sees_its_own_batch_writes(world):
    b = box(world)
    b.write_files(files("factions/new-state.md", content="hello"))
    assert b.read_files(["factions/new-state.md"])["files"] == {"factions/new-state.md": "hello"}
    assert b.written == ["factions/new-state.md"]

def test_schemas():
    assert [t["name"] for t in TOOL_SCHEMAS] == ["read_necessary_files", "read_files", "write_files"]
    assert TOOL_SCHEMAS[2]["input_schema"]["required"] == ["files"]
    assert TOOL_SCHEMAS[2]["input_schema"]["properties"]["files"]["items"]["required"] == ["path", "content"]
    assert all(t["strict"] is True and t["input_schema"]["additionalProperties"] is False
               for t in TOOL_SCHEMAS)


def test_windows_names_and_nothing_written(world):
    b = box(world, mode="revision")
    for bad in ("factions/CON.md", "factions/NUL.md", "factions/aux.md", "factions/k*.md"):
        with pytest.raises(ToolError):
            b.write_files(files(bad))
        assert bad in b.read_files([bad])["errors"]
    assert b.written == [] and "CON.md" not in os.listdir(world / "factions")
    before = (world / "population" / "karth-city.md").read_bytes()
    with pytest.raises(ToolError):
        b.write_files(files("population/karth-city.md"))
    assert b.written == [] and (world / "population" / "karth-city.md").read_bytes() == before
    with pytest.raises(ToolError):
        b.write_files(files("population/brand-new.md"))
    assert not (world / "population" / "brand-new.md").exists()


def test_os_errors_wrapped(world):
    b = box(world, mode="revision")
    (world / "factions" / "dir.md").mkdir()
    (world / "factions" / "bad.md").write_bytes(b"\xff\xfe\x00\xff")
    out = b.read_files(["factions/dir.md", "factions/bad.md"])
    assert out["files"] == {} and set(out["errors"]) == {"factions/dir.md", "factions/bad.md"}
    with pytest.raises(ToolError):
        b.write_files(files("factions/dir.md"))
    assert b.written == []


def test_read_necessary_skips_bad_minimal_paths(world):
    b = ToolBox("factions", world, ["../x", "factions/CON.md", "factions/karth.md"], "tick", Limits())
    out = b.read_necessary_files()
    assert out["../x"] == "" and out["factions/CON.md"] == "" and "Karth" in out["factions/karth.md"]


def test_revision_mode_has_no_file_cap(world):
    b = ToolBox("factions", world, [], "tick", Limits())
    b.write_files(files(*[f"factions/x{n}.md" for n in range(4)]))
    b.begin_revision()
    b.write_files(files(*[f"factions/y{n}.md" for n in range(3)]))
    b.write_files(files("factions/y3.md"))
    assert len(b.written) == 8


def test_render_minimal():
    assert render_minimal({"a.md": "x", "b.md": ""}) == "=== a.md ===\nx\n=== b.md ===\n(empty)\n"


def test_agent_session_offers_read_necessary_files_and_the_chronicler_does_not():
    from chronicler.config import Limits
    from chronicler.runner import AgentSession, ChronSession
    agent = AgentSession(None, "m", "S", ToolBox("factions", Path("."), [], "tick", Limits()), Limits())
    assert "read_necessary_files" in [t["name"] for t in agent._tool_schemas()]
    chron = ChronSession(None, "m", "S", Limits())
    assert chron._tool_schemas() is None


def test_shared_files_and_minimal_set(world):
    from chronicler.textio import write_text
    write_text(world / "observations" / "population.md", "x\n")
    write_text(world / "observations" / "economy.md", "x\n")
    shared = shared_files(world)
    assert shared == ["observations/population.md", "observations/economy.md"]
    m = minimal_set("factions", [], [], shared=shared)
    assert "observations/economy.md" in m and "observations/population.md" in m
    assert m.index("observations/population.md") > m.index("technology/conflicts.yaml")
    assert not any(p.startswith("observations/") for p in minimal_set("continuity", [], [], ["factions"], shared))
    assert shared_files(world / "nowhere") == []
    write_text(world / "reports" / "economy.md", "x\n")
    write_text(world / "reports" / "environment.md", "x\n")
    assert shared_files(world) == ["observations/population.md", "observations/economy.md",
                                   "reports/environment.md", "reports/economy.md"]


def test_list_files_lists_active_entity_files(world):
    from chronicler.textio import write_text
    write_text(world / "_archive" / "factions" / "old.md", "---\nid: old\nname: Old\ntype: state\n---\n")
    b = box(world)
    assert "factions/karth.md | Karth | state" in b.list_files("factions").splitlines()
    assert "old" not in b.list_files("factions")
    b.write_files(files("factions/aaa.md", content="---\nid: aaa\nname: Aaa\ntype: guild\n---\n"))
    b.write_files(files("factions/broken.md", content="no frontmatter\n"))
    lines = b.list_files("factions").splitlines()
    assert lines == ["factions/aaa.md | Aaa | guild", "factions/broken.md",
                     "factions/karth.md | Karth | state", "factions/velm.md | Velm | state"]
    assert b.read_log == []


def test_list_files_empty_folder(world):
    assert box(world).list_files("culture") == "(no files)"


def test_list_files_refuses_other_folders(world):
    b = box(world)
    for bad in ("canon", "_archive/factions", "ticks", "../x"):
        with pytest.raises(ToolError):
            b.list_files(bad)


def test_tool_schemas_by_role():
    assert "list_files" not in [t["name"] for t in tool_schemas("continuity")]
    assert [t["name"] for t in tool_schemas("economy")][-3:] == ["touch_files", "replace_in_files", "list_files"]
    assert len(tool_schemas("economy")) == len(tool_schemas("continuity")) + 3
    assert all(t["strict"] for t in tool_schemas("economy"))


def tbox(world, **kw):
    return ToolBox("factions", world, [], kw.pop("mode", "tick"), Limits(), today="105-03-09", **kw)


def test_touch_files_sets_only_as_of(world):
    from chronicler.entity import parse_entity
    from chronicler.textio import read_text
    before = read_text(world / "factions" / "karth.md")
    b = tbox(world)
    out = b.touch_files(["factions/karth.md", "factions/velm.md"])
    assert out == {"ok": True, "succeeded": ["factions/karth.md", "factions/velm.md"], "failed": {}}
    after = read_text(world / "factions" / "karth.md")
    assert parse_entity(after, "x").as_of == "105-03-09"
    old_as_of = parse_entity(before, "x").as_of
    assert after.replace("105-03-09", old_as_of) == before
    assert b.written == ["factions/karth.md", "factions/velm.md"]


def test_touch_files_reports_each_failure(world):
    b = tbox(world)
    out = b.touch_files(["factions/karth.md", "factions/missing.md", "population/karth-city.md", "state.yaml",
                         "../../outside.txt"])
    assert out["ok"] is False and out["succeeded"] == ["factions/karth.md"]
    assert set(out["failed"]) == {"factions/missing.md", "population/karth-city.md", "state.yaml", "../../outside.txt"}
    assert all(out["failed"].values())
    assert b.written == ["factions/karth.md"]


def test_touch_files_refuses_a_file_that_is_not_an_entity_and_without_a_date(world):
    from chronicler.textio import write_text
    write_text(world / "factions" / "plain.md", "no frontmatter\n")
    out = tbox(world).touch_files(["factions/plain.md"])
    assert out["succeeded"] == [] and "factions/plain.md" in out["failed"]
    with pytest.raises(ToolError):
        ToolBox("factions", world, [], "tick", Limits()).touch_files(["factions/karth.md"])
    for bad in ("factions/karth.md", [1]):
        with pytest.raises(ToolError):
            tbox(world).touch_files(bad)
    with pytest.raises(ToolError):
        tbox(world, read_only=True).touch_files(["factions/karth.md"])
    with pytest.raises(ToolError):
        tbox(world, mode="preflight").touch_files(["factions/karth.md"])


def test_touch_files_counts_toward_the_explore_cap(world):
    b = tbox(world, mode="explore")
    names = ["factions/karth.md", "factions/velm.md"]
    for i in range(Limits().explore_files - 2):
        b.write_files(files(f"factions/n{i}.md"))
    assert b.touch_files(names)["failed"] == {}
    b.write_files(files(*names, content="again\n"))
    out = b.replace_in_files([{"path": "factions/z.md", "old_text": "a", "new_text": "b"}])
    assert out["ok"] is False


def edit(path, old, new):
    return {"path": path, "old_text": old, "new_text": new}


def test_replace_in_files_edits_file_by_file(world):
    from chronicler.textio import read_text
    b = tbox(world)
    out = b.replace_in_files([edit("factions/karth.md", "A grain kingdom", "A barley kingdom"),
                              edit("factions/karth.md", "The Grain Kingdom", "The Barley Kingdom"),
                              edit("factions/velm.md", "no such text", "x"),
                              edit("factions/missing.md", "a", "b"),
                              edit("canon/factions.md", "council", "senate")])
    assert out["ok"] is False and out["succeeded"] == ["factions/karth.md"]
    assert set(out["failed"]) == {"factions/velm.md", "factions/missing.md", "canon/factions.md"}
    text = read_text(world / "factions" / "karth.md")
    assert "A barley kingdom" in text and "The Barley Kingdom" in text
    assert "Velm" in read_text(world / "factions" / "velm.md")
    assert b.written == ["factions/karth.md"]


def test_replace_in_files_is_all_or_nothing_per_file_and_needs_one_match(world):
    from chronicler.textio import read_text
    before = read_text(world / "factions" / "karth.md")
    b = tbox(world)
    out = b.replace_in_files([edit("factions/karth.md", "A grain kingdom", "A barley kingdom"),
                              edit("factions/karth.md", "k", "K")])
    assert out["succeeded"] == [] and "occurs" in out["failed"]["factions/karth.md"]
    assert read_text(world / "factions" / "karth.md") == before
    out = b.replace_in_files([edit("factions/karth.md", "", "x"), {"path": "factions/velm.md", "old_text": "a"},
                              {"old_text": "a", "new_text": "b"}])
    assert out["succeeded"] == [] and len(out["failed"]) == 3
    assert read_text(world / "factions" / "karth.md") == before and b.written == []


def test_replace_in_files_refusals(world):
    with pytest.raises(ToolError):
        tbox(world).replace_in_files("factions/karth.md")
    with pytest.raises(ToolError):
        tbox(world, read_only=True).replace_in_files([edit("factions/karth.md", "Karth", "K")])
    with pytest.raises(ToolError):
        tbox(world).replace_in_files([edit(f"factions/f{i}.md", "a", "b") for i in range(Limits().tool_batch_files + 1)])


def test_agent_session_runs_the_new_tools(world):
    import json
    from chronicler.runner import AgentSession
    s = AgentSession(None, "m", "S", tbox(world), Limits())
    out = json.loads(s._run_tool("touch_files", {"paths": ["factions/karth.md", "factions/nope.md"]}))
    assert out["succeeded"] == ["factions/karth.md"] and list(out["failed"]) == ["factions/nope.md"]
    out = json.loads(s._run_tool("replace_in_files", {"edits": [edit("factions/velm.md", "A mountain hold", "A hold")]}))
    assert out == {"ok": True, "succeeded": ["factions/velm.md"], "failed": {}}
    c = AgentSession(None, "m", "S", ToolBox("continuity", world, [], "audit", Limits(), today="1-01-01"), Limits())
    with pytest.raises(ToolError):
        c._run_tool("touch_files", {"paths": []})


def test_explore_box_keeps_its_reads_after_a_revision(world):
    from chronicler.textio import write_text
    write_text(world / "chronicle" / "P-0001-100-01-01.md", "A pass.\n")
    b = box(world, mode="explore")
    b.begin_revision()
    path = "chronicle/P-0001-100-01-01.md"
    assert b.read_files([path])["files"] == {path: "A pass.\n"}
    assert path in [e.path for e in b.read_log]
    assert path in box(world).read_files([path])["errors"]


def test_read_only_box_refuses_writes(world):
    b = ToolBox("factions", world, [], "explore", Limits(), read_only=True)
    for path in ("factions/karth.md", "observations/factions.md"):
        with pytest.raises(ToolError, match="A step is paused: this call may not write."):
            b.write_files(files(path))
    assert b.written == []


def test_list_files_in_an_explore_call(world):
    from chronicler.textio import write_text
    write_text(world / "chronicle" / "P-0001-100-01-01.md", "A pass.\n")
    write_text(world / "chronicle" / "P-0002-100-02-01.md", "Another.\n")
    write_text(world / "_archive" / "factions" / "old.md", "---\nid: old\nname: Old\ntype: state\n---\n")
    write_text(world / "_archive" / "economy" / "e.md", "---\nid: e\nname: E\ntype: market\n---\n")
    b = box(world, mode="explore")
    assert b.list_files("chronicle").splitlines() == ["chronicle/P-0001-100-01-01.md",
                                                      "chronicle/P-0002-100-02-01.md"]
    assert b.list_files("_archive/factions") == "_archive/factions/old.md | Old | state"
    assert b.read_log == []
    for bad in ("_archive/economy", "_archive", "_archive/factions/", "_archive\\factions", "../chronicle",
                "/chronicle", "_archive/factions/../economy"):
        with pytest.raises(ToolError):
            b.list_files(bad)
    t = box(world)
    for folder in ("chronicle", "_archive/factions"):
        with pytest.raises(ToolError):
            t.list_files(folder)


def test_explore_schema_widens_the_folder_enum():
    def enum(role, mode):
        return tool_schemas(role, mode)[-1]["input_schema"]["properties"]["folder"]["enum"]
    assert "chronicle" not in enum("factions", "tick")
    assert {"chronicle", "_archive/factions"} <= set(enum("factions", "explore"))
    assert "_archive/economy" not in enum("factions", "explore")
    assert tool_schemas("continuity", "explore") == tool_schemas("continuity")


def test_tool_errors_are_logged(world):
    import logging
    from chronicler.runner import AgentSession
    records = []

    class Grab(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("chronicler")
    handler = Grab()
    logger.addHandler(handler)
    level = logger.level
    logger.setLevel(logging.INFO)
    try:
        s = AgentSession(None, "m", "S", tbox(world), Limits(), name="T1-2-factions")
        s._run_tool("read_files", {"paths": ["factions/karth.md", "factions/gone.md"]})
        s._run_tool("touch_files", {"paths": ["factions/karth.md", "factions/nope.md"]})
        s._run_tool("replace_in_files", {"edits": [edit("factions/velm.md", "absent", "x")]})
        with pytest.raises(ToolError):
            s._run_tool("write_files", {"files": [{"path": "state.yaml", "content": "x"}]})
        out = s._answer(type("B", (), {"id": "t1", "name": "write_files",
                                       "input": {"files": [{"path": "state.yaml", "content": "x"}]}})(), False)
    finally:
        logger.removeHandler(handler)
        logger.setLevel(level)
    assert out["is_error"] is True
    assert "tool error T1-2-factions tool=read_files path=factions/gone.md reason=" in "\n".join(records)
    assert any(r.startswith("tool error T1-2-factions tool=touch_files path=factions/nope.md") for r in records)
    assert any(r.startswith("tool error T1-2-factions tool=replace_in_files path=factions/velm.md") for r in records)
    assert any(r.startswith("tool error T1-2-factions tool=write_files reason=Nothing was written") for r in records)
    assert not any("karth.md" in r for r in records)
