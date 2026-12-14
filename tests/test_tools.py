import json
import os
from pathlib import Path

import pytest

from src import history
from src.blocks import Choice
from src.calendar import Calendar, parse_date
from src.config import Limits
from src.textio import write_text
from src.tools import ToolError, WorldTools

L = Limits()
CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
TODAY = parse_date("100-06-30")
GOOD = {"about": ["karth"], "from": "100-02-01", "to": "100-03-01", "summary": "The siege of Karth began.",
        "description": "The League closed the river."}
BRIEF = "Ships sail west. What do they find?"
OPTIONS = ["An empty ocean.", "A second continent.", "The fleet turns back and the west stays unknown."]
ASK = {"boundary": "b-01", "brief": BRIEF, "options": OPTIONS}
STOP = "Do not ask again. Steer events away from this boundary."


@pytest.fixture
def tools(world):
    return WorldTools(world, "step", L, CAL, TODAY, 2)


def call(t, name, args):
    return json.loads(t.call(name, args))


def refusal(t, name, args) -> str:
    with pytest.raises(ToolError) as e:
        t.call(name, args)
    return str(e.value)


def second(block):
    return Choice(3, block.options[1])


def add_boundaries(world, *ids):
    path = world / "knowledge" / "boundaries.md"
    write_text(path, path.read_text(encoding="utf-8") + "".join(f"- [{i}] Something unknown\n" for i in ids))


def test_schemas_per_kind(world):
    def names(kind):
        return [s["name"] for s in WorldTools(world, kind, L, CAL, TODAY, 2).schemas()]
    base = ["read_files", "list_files", "write_files", "replace_in_files"]
    past = ["delete_files", "history_find", "history_read", "history_add"]
    assert names("step") == base + past + ["ask_user"]
    assert names("explore") == base + past + ["clarify"]
    assert names("genesis-world") == base + ["history_add"]
    for kind in ("step", "explore", "genesis-world"):
        for s in WorldTools(world, kind, L, CAL, TODAY, 2).schemas():
            assert s["strict"] is True and s["input_schema"]["additionalProperties"] is False


def test_read_files_mixes_found_and_errors(tools):
    paths = ["current.md", "knowledge/none.md", "world.yaml", "chronicle/P-0001-100-01-01.md", "chronicle/../state.yaml"]
    r = call(tools, "read_files", {"paths": paths})
    assert set(r["files"]) == {"current.md", "chronicle/P-0001-100-01-01.md"}
    assert set(r["errors"]) == {"knowledge/none.md", "world.yaml", "chronicle/../state.yaml"}


def test_list_files(tools):
    listed = tools.call("list_files", {"folder": "knowledge"}).splitlines()
    assert listed[1] == "knowledge/lands.md | The regions of Testia and their nature."
    assert tools.call("list_files", {"folder": "chronicle"}) == "chronicle/P-0001-100-01-01.md"
    with pytest.raises(ToolError):
        tools.call("list_files", {"folder": "genesis"})


@pytest.mark.parametrize("path", ["knowledge/../world.yaml", "knowledge\\x.md", "/knowledge/x.md", "world.yaml",
                                  "state.yaml", "chronicle/P-0001-100-01-01.md", "knowledge/Bad.md", "history.jsonl",
                                  "C:/x.md", "knowledge/./x.md", "knowledge/" + "a" * 300 + ".md"])
def test_write_refuses_paths_and_writes_nothing(tools, world, path):          # Review Focus 5
    message = refusal(tools, "write_files", {"files": [{"path": "knowledge/ok.md", "content": "# Ok\nd\n"},
                                                       {"path": path, "content": "x"}]})
    assert path in message and not (world / "knowledge/ok.md").exists() and tools.written == []


def test_write_names_every_bad_entry_and_refuses_a_path_twice(tools, world):
    ok = {"path": "knowledge/a.md", "content": "# A\nd"}
    message = refusal(tools, "write_files", {"files": [ok, ok, {"path": "state.yaml", "content": "x"}]})
    assert "knowledge/a.md" in message and "state.yaml" in message and not (world / "knowledge/a.md").exists()


def test_write_repairs_line_ends_and_final_newline(tools, world):             # Review Focus 5
    r = call(tools, "write_files", {"files": [{"path": "knowledge/a.md", "content": "# A\r\ndesc\r\n\rbody"},
                                              {"path": "current.md", "content": "x\n\n\n"}]})
    assert r == {"written": ["knowledge/a.md", "current.md"]}
    assert (world / "knowledge/a.md").read_bytes() == b"# A\ndesc\n\nbody\n"
    assert (world / "current.md").read_bytes() == b"x\n"
    assert tools.written == ["knowledge/a.md", "current.md"]


def test_replace_needs_exactly_one_match_and_is_all_or_nothing_per_file(tools, world):
    lands = (world / "knowledge/lands.md").read_bytes()
    r = call(tools, "replace_in_files", {"edits": [
        {"path": "knowledge/lands.md", "old_text": "walled city", "new_text": "ruin"},
        {"path": "knowledge/lands.md", "old_text": "no such text", "new_text": "x"},
        {"path": "current.md", "old_text": "counts 900.\r\n", "new_text": "counts 700.\r\n\r\n"},
        {"path": "world.yaml", "old_text": "Testia", "new_text": "x"},
        {"path": "knowledge/none.md", "old_text": "a", "new_text": "b"}]})
    assert r["succeeded"] == ["current.md"]
    assert set(r["failed"]) == {"knowledge/lands.md", "world.yaml", "knowledge/none.md"}
    assert (world / "knowledge/lands.md").read_bytes() == lands
    assert (world / "current.md").read_bytes().endswith(b"counts 700.\n")
    assert tools.written == ["current.md"]


@pytest.mark.parametrize("old", ["a", "aa", ""])
def test_replace_refuses_an_ambiguous_or_empty_old_text(tools, world, old):
    write_text(world / "knowledge/a.md", "# T\nd\naaa\n")
    r = call(tools, "replace_in_files", {"edits": [{"path": "knowledge/a.md", "old_text": old, "new_text": "b"}]})
    assert "knowledge/a.md" in r["failed"] and tools.written == []


def test_delete_refuses_boundaries(tools, world):
    message = refusal(tools, "delete_files", {"paths": ["knowledge/lands.md", "knowledge/boundaries.md",
                                                        "current.md", "knowledge/none.md"]})
    assert all(p in message for p in ("knowledge/boundaries.md", "current.md", "knowledge/none.md"))
    assert (world / "knowledge/lands.md").exists()
    assert call(tools, "delete_files", {"paths": ["knowledge/lands.md"]}) == {"deleted": ["knowledge/lands.md"]}
    assert not (world / "knowledge/lands.md").exists() and tools.written == ["knowledge/lands.md"]


def test_history_find_needs_a_filter_and_is_not_a_read(tools):
    for none in ({}, {"about": []}, {"text": "  "}, {"limit": 5}, {"about": None, "from": None}):
        with pytest.raises(ToolError):
            tools.call("history_find", none)
    r = call(tools, "history_find", {"about": ["karth"]})
    assert r["rows"][0]["id"] == "h-000001" and r["left_out"] == 0 and tools.reads == []


def test_history_find_clamps_the_limit(world):
    t = WorldTools(world, "step", Limits(history_find_max=2), CAL, TODAY, 2)
    t.call("history_add", {"entries": [GOOD, GOOD]})
    for limit, shown in ((0, 1), (-7, 1), (1, 1), (100, 2), (None, 2)):
        r = call(t, "history_find", {"about": ["karth"], "limit": limit})
        assert len(r["rows"]) == shown and r["left_out"] == 3 - shown


def test_history_read_counts_found_ids_each_time(tools):
    r = call(tools, "history_read", {"ids": ["h-000001", "h-000404", "h-000001"]})
    assert [e["id"] for e in r["entries"]] == ["h-000001"] and set(r["errors"]) == {"h-000404"}
    assert r["entries"][0]["description"] == "Settlers from the coast raised the first wall."
    call(tools, "history_read", {"ids": ["h-000001"]})
    assert tools.reads == ["h-000001", "h-000001"]


def test_history_add_all_or_nothing_names_every_bad_entry(tools, world):
    message = refusal(tools, "history_add", {"entries": [GOOD, {**GOOD, "to": "100-07-01"}, {**GOOD, "summary": ""},
                                                         {**GOOD, "replace": "h-000001"}, "x"]})
    assert all(f"entry {n}" in message for n in (2, 3, 4, 5)) and "entry 1" not in message
    assert len(history.load(world)) == 1 and tools.added == []
    assert call(tools, "history_add", {"entries": [GOOD]})["ids"] == ["h-000002"]
    added = history.load(world)[1]
    assert added.prompt == "P-0002" and added.recorded == "100-06-30" and tools.added == ["h-000002"]


def test_history_add_at_genesis_only_for_a_known_world(world):
    new = WorldTools(world, "genesis-world", L, CAL, TODAY, 1)
    assert refusal(new, "history_add", {"entries": [GOOD]}) == \
        "A new world has no recorded past; its history is established later."
    known = WorldTools(world, "genesis-world", Limits(genesis_history=2), CAL, TODAY, 1, known_world=True)
    known.call("history_add", {"entries": [GOOD]})
    with pytest.raises(ToolError):
        known.call("history_add", {"entries": [GOOD, GOOD]})
    known.call("history_add", {"entries": [GOOD]})
    assert len(history.load(world)) == 3


def test_batch_limits(tools, world):
    edit = {"path": "knowledge/a.md", "content": "x"}
    assert "41" in refusal(tools, "read_files", {"paths": ["current.md"] * 41})
    assert "41" in refusal(tools, "write_files",
                           {"files": [{**edit, "path": f"knowledge/f{i}.md"} for i in range(41)]})
    assert "21" in refusal(tools, "history_read", {"ids": ["h-000001"] * 21})
    assert "51" in refusal(tools, "history_add", {"entries": [GOOD] * 51})
    assert tools.reads == [] and len(history.load(world)) == 1 and not (world / "knowledge/f0.md").exists()


@pytest.mark.parametrize("name, args", [
    ("read_files", None), ("read_files", []), ("read_files", {}), ("read_files", {"paths": "current.md"}),
    ("read_files", {"paths": [1]}), ("read_files", {"paths": [], "more": 1}), ("read_files", {"paths": ["\ud800"]}),
    ("list_files", {}), ("list_files", {"folder": ["knowledge"]}),
    ("write_files", {"files": {}}), ("write_files", {"files": ["x"]}), ("write_files", {"files": [{"path": "current.md"}]}),
    ("write_files", {"files": [{"path": "current.md", "content": 1}]}),
    ("write_files", {"files": [{"path": "current.md", "content": "\ud800"}]}),
    ("replace_in_files", {"edits": [None]}), ("replace_in_files", {"edits": [{"path": 1, "old_text": "a", "new_text": "b"}]}),
    ("delete_files", {"paths": None}),
    ("history_find", {"about": "karth"}), ("history_find", {"about": [3]}), ("history_find", {"text": 3}),
    ("history_find", {"from": "soon"}), ("history_find", {"to": "100-13-01"}), ("history_find", {"from": 100}),
    ("history_find", {"about": ["karth"], "limit": "5"}), ("history_find", {"about": ["karth"], "limit": True}),
    ("history_find", {"labels": ["karth"]}),
    ("history_read", {"ids": "h-000001"}), ("history_read", {"ids": [{}]}),
    ("history_add", {"entries": GOOD}), ("history_add", {"entries": [None]}),
    ("history_add", {"entries": [{**GOOD, "about": "karth"}]}), ("history_add", {"entries": [{**GOOD, "to": "soon"}]}),
    ("ask_user", {**ASK, "boundary": 1}), ("ask_user", {**ASK, "options": "abc"}),
    ("ask_user", {**ASK, "options": [1, 2, 3]}), ("ask_user", {**ASK, "brief": None}),
])
def test_wrong_arguments_are_refused(world, name, args):
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=second)
    with pytest.raises(ToolError):
        t.call(name, args)
    assert t.written == [] and t.reads == [] and t.added == [] and t.inquiries == []


def test_ask_user_returns_the_choice_and_records_it(world):
    asked = []
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=lambda b: (asked.append(b), second(b))[1])
    r = call(t, "ask_user", ASK)
    assert r == {"choice": "2", "text": "A second continent."} and asked[0].boundary == "b-01"
    assert t.inquiries == [{"boundary": "b-01", "brief": BRIEF, "options": OPTIONS, "choice": "2",
                            "text": "A second continent."}]
    assert t.settled_now() == {"inquiries": t.inquiries, "clarification": None}


@pytest.mark.parametrize("bad", [
    {"boundary": "b-09"}, {"brief": "A. B. C. Where?"}, {"options": OPTIONS[:2]},
    {"options": ["x" * 201, "b", "c"]},
])
def test_ask_user_refusals(world, bad):
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=second)
    with pytest.raises(ToolError):
        t.call("ask_user", {**ASK, **bad})
    assert t.inquiries == []


def test_ask_user_refuses_a_boundary_twice_and_a_third_inquiry(world):
    add_boundaries(world, "b-02", "b-03")
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=second)
    t.call("ask_user", ASK)
    assert STOP in refusal(t, "ask_user", ASK)
    t.call("ask_user", {**ASK, "boundary": "b-02"})
    assert STOP in refusal(t, "ask_user", {**ASK, "boundary": "b-03"})
    assert len(t.inquiries) == 2


def test_settled_inquiries_count_and_are_not_asked_again(world):
    add_boundaries(world, "b-02", "b-03")
    earlier = {"boundary": "b-09", "brief": BRIEF, "options": OPTIONS, "choice": "own", "text": "Ice."}
    settled = {"inquiries": [earlier], "clarification": None}
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=second, settled=settled)
    assert STOP in refusal(t, "ask_user", {**ASK, "boundary": "b-09"})   # gone from the file by now
    t.call("ask_user", ASK)
    assert STOP in refusal(t, "ask_user", {**ASK, "boundary": "b-02"})
    assert t.settled_now()["inquiries"] == [earlier, *t.inquiries] and settled["inquiries"] == [earlier]


def test_clarify_once(world):
    t = WorldTools(world, "explore", L, CAL, TODAY, 2, clarify=lambda q: "The city.")
    assert call(t, "clarify", {"question": "Which Karth?"}) == {"reply": "The city."}
    assert t.clarification == {"question": "Which Karth?", "reply": "The city."}
    with pytest.raises(ToolError):
        t.call("clarify", {"question": "And when?"})
    later = WorldTools(world, "explore", L, CAL, TODAY, 2, clarify=lambda q: "x", settled=t.settled_now())
    assert later.settled_now()["clarification"] == t.clarification
    with pytest.raises(ToolError):
        later.call("clarify", {"question": "Which Karth?"})
    for bad in ({}, {"question": " "}, {"question": 1}):
        with pytest.raises(ToolError):
            WorldTools(world, "explore", L, CAL, TODAY, 2).call("clarify", bad)


def test_counts_each_call_by_name(tools):
    tools.call("read_files", {"paths": []})
    with pytest.raises(ToolError):
        tools.call("read_files", {})
    with pytest.raises(ToolError):
        tools.call("nonsense", {})
    assert tools.counts == {"read_files": 2}


def test_unknown_tool_for_kind(world):
    message = refusal(WorldTools(world, "explore", L, CAL, TODAY, 2), "ask_user", {})
    assert message == "Unknown tool: ask_user"


def test_write_refuses_a_device_name(tools, world):
    message = refusal(tools, "write_files", {"files": [{"path": "knowledge/nul.md", "content": "# N\nd"}]})
    assert "knowledge/nul.md" in message and tools.written == []


def test_delete_is_all_or_nothing(tools, world, monkeypatch):
    write_text(world / "knowledge/a.md", "# A\nd\n")
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path.name == "lands.md":
            raise PermissionError(13, "Permission denied")
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", locked)
    message = refusal(tools, "delete_files", {"paths": ["knowledge/a.md", "knowledge/lands.md"]})
    assert "knowledge/lands.md" in message and tools.written == []
    assert (world / "knowledge/a.md").read_bytes() == b"# A\nd\n" and (world / "knowledge/lands.md").exists()


def link_folder(link, target):
    """A junction on Windows, else a symlink; the test is skipped where neither can be made."""
    try:
        if os.name == "nt":
            import _winapi
            _winapi.CreateJunction(str(target), str(link))
        else:
            os.symlink(target, link, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"cannot make a link: {exc}")


def outside_of(world, folder):
    """Move a folder of the world away and leave a link to it in its place."""
    target = world.parent / f"outside-{folder}"
    (world / folder).rename(target)
    link_folder(world / folder, target)
    return target


def snapshot(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def test_a_linked_knowledge_folder_is_out_of_reach(world):
    outside = outside_of(world, "knowledge")
    before = snapshot(outside)
    t = WorldTools(world, "step", L, CAL, TODAY, 2, ask_user=second)
    r = call(t, "read_files", {"paths": ["knowledge/lands.md"]})
    assert r["files"] == {} and "link" in r["errors"]["knowledge/lands.md"]
    assert "link" in refusal(t, "list_files", {"folder": "knowledge"})
    assert "link" in refusal(t, "write_files", {"files": [{"path": "knowledge/new.md", "content": "# N\nd"}]})
    edit = {"path": "knowledge/lands.md", "old_text": "walled city", "new_text": "ruin"}
    assert "link" in call(t, "replace_in_files", {"edits": [edit]})["failed"]["knowledge/lands.md"]
    assert "link" in refusal(t, "delete_files", {"paths": ["knowledge/lands.md"]})
    assert "link" in refusal(t, "ask_user", ASK)
    assert snapshot(outside) == before and t.written == [] and t.inquiries == []


def test_a_linked_chronicle_folder_is_out_of_reach(tools, world):
    outside_of(world, "chronicle")
    path = "chronicle/P-0001-100-01-01.md"
    r = call(tools, "read_files", {"paths": [path]})
    assert r["files"] == {} and "link" in r["errors"][path]
    assert "link" in refusal(tools, "list_files", {"folder": "chronicle"})
