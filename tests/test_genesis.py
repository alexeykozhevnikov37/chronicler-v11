import copy
import json
import threading

import pytest

from src.chronicle import narrative_of
from src.genesis import GenesisFailed, GenesisFlow, Premise, Question, Sheet
from src.gitops import GitError
from src.knowledge import EMPTY_BOUNDARIES
from src.runner import Stopped
from src.step import FAILURES
from src.textio import load_yaml, read_text
from src.worlds import GENESIS_MARKER, list_worlds, read_genesis_debug
from tests.fakes import FakeClient, final, response, tool

SHEET = {"known_world": False, "magic": "low", "magic_notes": "Rare and costly.",
         "prolog": "A grain kingdom fills the lowlands, and the year is 100.",
         "world_notes": ["Keep the telling dry."], "imagined": ["Salt is traded by weight."],
         "calendar": {"months": [{"name": "Sowing", "days": 30}, {"name": "Reaping", "days": 31}],
                      "seasons": [{"name": "Spring", "months": ["Sowing"]}], "start_date": "100-01-01"}}
KNOWN = {**SHEET, "known_world": True, "imagined": []}

CURRENT = "Current as of 100-01-01.\n\n## Ongoing\n- Karth: the harvest is in\n"
HEADLINE = "The world begins"
ENTRY = {"about": ["karth"], "from": "90-01-01", "to": "90-01-01", "summary": "Karth was founded.",
         "description": "The first wall was raised."}
PREMISE = Premise("Valdoria", "A grain world.")


def sheet_turn(sheet=SHEET):
    return final({"question": None, "sheet": sheet})


def question_turn(text="Is there magic?"):
    return final({"question": text, "sheet": None})


def use(name, args, id="t1"):
    return response(tool(name, args, id), stop="tool_use")


def write_current(text=CURRENT):
    return use("write_files", {"files": [{"path": "current.md", "content": text}]})


def headline(text=HEADLINE):
    return final({"headline": text})


def world_turns():
    return [write_current(), headline()]


def script(flow, *responses):
    flow.client = FakeClient(list(responses))
    return flow.client


def with_sheet(flow, sheet=SHEET, premise=PREMISE):
    script(flow, sheet_turn(sheet))
    assert isinstance(flow.start(premise), Sheet)
    return flow


def confirm(flow, *responses):
    script(flow, *(responses or world_turns()))
    return flow.confirm()


def payload(client, request=0):
    content = client.calls[request]["messages"][0]["content"]
    text = content if isinstance(content, str) else content[0]["text"]
    return load_yaml(text.split("```yaml\n")[1].split("```")[0])


def sent(client, request=0):
    content = client.calls[request]["messages"][0]["content"]
    return content if isinstance(content, str) else content[0]["text"]


def section(text, title):
    return text.split(f"=== {title} ===\n")[1].split("\n=== ")[0]


def empty(folder):
    return not folder.exists() or not any(folder.iterdir())


@pytest.fixture
def events():
    return []


@pytest.fixture
def flow(settings, events):
    return GenesisFlow(settings, FakeClient([]), events.append, threading.Event())


# ---- the sheet -------------------------------------------------------------

def test_question_then_sheet(flow):
    client = script(flow, question_turn(), sheet_turn())
    assert flow.start(PREMISE) == Question("Is there magic?")
    assert flow.answer(" Little. ") == Sheet(SHEET)
    assert flow.premise == PREMISE
    assert payload(client) == {"description": "A grain world.", "questions": [], "changes": [],
                               "questions_left": 3, "register": 50}
    assert payload(client, 1) == {"description": "A grain world.", "changes": [], "questions_left": 2, "register": 50,
                                  "questions": [{"question": "Is there magic?", "answer": "Little."}]}
    assert [e["kind"] for e in flow.call_log] == ["genesis-sheet", "genesis-sheet"]


def test_fourth_question_is_an_invalid_answer(flow):
    client = script(flow, *[question_turn(f"Q{i}?") for i in range(1, 5)], sheet_turn())
    step = flow.start(PREMISE)
    for _ in range(3):
        assert isinstance(step, Question)
        step = flow.answer("Yes.")
    assert isinstance(step, Sheet)
    assert payload(client, 3)["questions_left"] == 0
    assert "no more questions" in client.calls[4]["messages"][-1]["content"]


@pytest.mark.parametrize("turn", [
    {"question": None, "sheet": None},
    {"question": "Q?", "sheet": SHEET},
    {"question": "  ", "sheet": None},
    {"question": None, "sheet": {**SHEET, "prolog": ""}},
])
def test_bad_turn_is_sent_back(flow, turn):
    client = script(flow, final(turn), sheet_turn())
    assert flow.start(PREMISE) == Sheet(SHEET)
    assert "invalid" in client.calls[1]["messages"][-1]["content"]


def test_the_image_goes_with_every_turn_and_the_world_call(flow, settings):
    premise = Premise("Valdoria", "A grain world.", ("image/png", b"\x89PNG"))
    client = script(flow, question_turn(), sheet_turn())
    flow.start(premise)
    flow.answer("No.")
    assert [c["messages"][0]["content"][1]["type"] for c in client.calls] == ["image", "image"]
    wid = confirm(flow)
    assert flow.client.calls[0]["messages"][0]["content"][1]["source"]["media_type"] == "image/png"
    assert (settings.worlds_home / wid / "genesis" / "map.png").read_bytes() == b"\x89PNG"


@pytest.mark.parametrize("name", ["", "???"])
def test_bad_names_refused_before_calls(flow, name):
    with pytest.raises(ValueError):
        flow.start(Premise(name, "A grain world."))
    assert flow.client.calls == []


def test_blank_input_refused(flow):
    client = script(flow, question_turn())
    with pytest.raises(ValueError):
        flow.start(Premise("Valdoria", "  "))
    flow.start(PREMISE)
    with pytest.raises(ValueError):
        flow.answer("  ")
    assert len(client.calls) == 1


def test_deny_gives_three_more_questions_and_keeps_changes(flow):
    asked = [question_turn("Q1?"), question_turn("Q2?"), question_turn("Q3?"), sheet_turn()]
    client = script(flow, *asked, *asked, sheet_turn())
    flow.start(PREMISE)
    for _ in range(3):
        flow.answer("Yes.")
    step = flow.deny("Make it grim.")
    for _ in range(3):
        assert isinstance(step, Question)
        step = flow.answer("Yes.")
    assert isinstance(step, Sheet)
    assert payload(client, 4)["questions_left"] == 3 and len(payload(client, 4)["questions"]) == 3
    flow.deny("Add a sea.", Premise("Valdoria", "A salt world."))
    p = payload(client, 8)
    assert p["changes"] == [{"sheet": SHEET, "changes": "Make it grim."},
                            {"sheet": SHEET, "changes": "Add a sea."}]
    assert p["description"] == "A salt world." and len(p["questions"]) == 6


def test_every_turn_after_a_denial_carries_each_denied_sheet_with_its_changes(flow):
    second = {**SHEET, "prolog": "A salt kingdom."}
    client = script(flow, sheet_turn(), question_turn(), sheet_turn(second), sheet_turn())
    flow.start(PREMISE)
    flow.deny("More salt.")
    flow.answer("Yes.")
    flow.deny("", Premise("Valdoria", "A salt world."))   # only the description changed
    first = {"sheet": SHEET, "changes": "More salt."}
    assert [payload(client, n)["changes"] for n in range(4)] == [
        [], [first], [first], [first, {"sheet": second, "changes": ""}]]


@pytest.mark.parametrize("how", ["stopped", "failed"])
def test_a_deny_that_does_not_finish_leaves_the_flow_as_it_was(flow, how):
    with_sheet(flow)
    if how == "stopped":
        flow.stop.set()
        script(flow, sheet_turn())
        error = Stopped
    else:
        script(flow, *[final({"question": None, "sheet": None})] * 10)
        error = Exception
    with pytest.raises(error):
        flow.deny("More salt.")
    assert flow.sheet == Sheet(SHEET)
    flow.stop.clear()
    client = script(flow, sheet_turn())
    flow.deny("Add a sea.")
    assert payload(client)["changes"] == [{"sheet": SHEET, "changes": "Add a sea."}]


def test_nothing_on_disk_before_confirm(flow, settings):
    script(flow, question_turn(), sheet_turn(), sheet_turn())
    flow.start(PREMISE)
    flow.answer("No.")
    flow.deny("More salt.")
    assert empty(settings.worlds_home)


# ---- confirm ---------------------------------------------------------------

def test_confirm_builds_the_world(flow, settings, repo_cls):
    with_sheet(flow)
    wid = confirm(flow)
    w = settings.worlds_home / wid
    repo = repo_cls(w)
    assert wid == "valdoria" and repo.live_prompts() == [1] and repo.is_clean() and flow.warning == ""
    assert repo.subjects() == ["[valdoria] P-0001 100-01-01 | The world begins", "genesis: world sheet"]
    assert load_yaml(read_text(w / "world.yaml"))["name"] == "Valdoria"
    assert load_yaml(read_text(w / "state.yaml")) == {"date": "100-01-01", "last_span": None}
    assert read_text(w / "world_notes.md") == "- [n-01] Keep the telling dry. (source: P-0001)\n"
    assert narrative_of(w, 1).strip() == SHEET["prolog"]
    assert read_text(w / "current.md") == CURRENT and read_text(w / "history.jsonl") == ""
    assert read_text(w / "knowledge" / "boundaries.md") == EMPTY_BOUNDARIES
    assert load_yaml(read_text(w / "genesis" / "sheet.yaml")) == SHEET
    assert read_text(w / "genesis" / "premise.md") == "# Valdoria\n\nA grain world.\n"
    assert read_text(w / "genesis" / "questions.md") == "# Questions and changes\n"
    assert not (w / ".git" / "chronicler" / GENESIS_MARKER).exists()
    log = read_genesis_debug(w / ".git" / "chronicler")
    assert [e["kind"] for e in log] == ["genesis-sheet", "genesis-world"]
    assert [x.id for x in list_worlds(settings)] == ["valdoria"]


def test_questions_and_changes_are_recorded_and_given_to_the_world_call(flow, settings):
    script(flow, question_turn(), sheet_turn(), sheet_turn())
    flow.start(PREMISE)
    flow.answer("Little.")
    flow.deny("More salt.")
    flow.set_register(80)
    wid = confirm(flow)
    text = read_text(settings.worlds_home / wid / "genesis" / "questions.md")
    assert "Is there magic?" in text and "Answer: Little." in text and "More salt." in text
    given = sent(flow.client)
    assert load_yaml(section(given, "call")) == {"kind": "genesis-world", "date": "100-01-01", "register": 80}
    assert load_yaml(section(given, "genesis")) == {
        "description": "A grain world.", "changes": ["More salt."], "sheet": SHEET,
        "questions": [{"question": "Is there magic?", "answer": "Little."}]}
    assert "=== history rows ===" not in given


def test_set_units_applies_to_the_calls_from_now_on(flow):
    client = script(flow, sheet_turn())
    flow.set_units("US")
    flow.start(PREMISE)
    assert client.calls[0]["system"][0]["text"].startswith("UNITS=US")


def test_set_register_applies_to_the_sheet_calls_from_now_on(flow):
    client = script(flow, sheet_turn(), sheet_turn())
    flow.set_register(80)
    flow.start(PREMISE)
    flow.set_register(20)
    flow.deny("More salt.")
    assert [payload(client, n)["register"] for n in (0, 1)] == [80, 20]


def test_name_is_in_no_request(flow):
    seen = []
    client = script(flow, question_turn(), sheet_turn(), sheet_turn())
    flow.start(PREMISE)
    flow.answer("No.")
    flow.deny("More salt.")
    seen += client.calls
    confirm(flow, use("read_files", {"paths": ["knowledge/boundaries.md", "world.yaml"]}, "r1"),
            write_current("Current as of 1-01-01.\n"), headline(), *world_turns())
    seen += flow.client.calls
    assert len(seen) == 8 and "valdoria" not in repr(seen).lower()


def test_history_add_refused_in_a_new_world_and_allowed_in_a_known_one(flow, settings):
    add = use("history_add", {"entries": [ENTRY]}, "h1")
    with_sheet(flow)
    wid = confirm(flow, add, *world_turns())
    result, = flow.client.calls[1]["messages"][-1]["content"]
    assert result["is_error"] and "no recorded past" in result["content"]
    assert read_text(settings.worlds_home / wid / "history.jsonl") == ""

    with_sheet(flow, KNOWN, Premise("Rome", "Rome under the kings."))
    wid = confirm(flow, use("history_add", {"entries": [ENTRY]}, "h1"), *world_turns())
    line = json.loads(read_text(settings.worlds_home / wid / "history.jsonl"))
    assert (line["id"], line["prompt"], line["recorded"]) == ("h-000001", "P-0001", "100-01-01")


def test_world_call_lint_error_is_revised(flow, settings, events):
    with_sheet(flow)
    later = CURRENT.replace("100-01-01", "100-02-01")
    wid = confirm(flow, write_current(later), headline(), *world_turns())
    assert "- current.md: " in flow.client.calls[2]["messages"][-1]["content"]
    assert read_text(settings.worlds_home / wid / "current.md") == CURRENT
    assert {"kind": "phase", "phase": "lint"} in events


def test_bad_headline_is_sent_back(flow):
    with_sheet(flow)
    confirm(flow, write_current(), headline("two\nlines"), headline())
    assert "- headline: " in flow.client.calls[2]["messages"][-1]["content"]


def test_failed_world_call_deletes_the_repository_and_keeps_the_sheet(flow, settings):
    with_sheet(flow)
    bad = [write_current(), headline(""), headline(""), headline("")]
    with pytest.raises(GenesisFailed) as e:
        confirm(flow, *bad, *copy.deepcopy(bad))
    assert str(e.value) == FAILURES["invalid_answer"]
    assert not (settings.worlds_home / "valdoria").exists()
    assert len(flow.client.calls) == 8
    assert confirm(flow) == "valdoria"


def test_second_run_starts_from_the_first_commit(flow, settings):
    with_sheet(flow)
    stray = use("write_files", {"files": [{"path": "knowledge/stray.md", "content": "# S\nStray.\n"}]}, "s")
    wid = confirm(flow, stray, headline(""), headline(""), headline(""), *world_turns())
    assert not (settings.worlds_home / wid / "knowledge" / "stray.md").exists()


def test_stopped_world_call_leaves_no_world(flow, settings):
    with_sheet(flow)
    flow.stop.set()
    with pytest.raises(Stopped):
        confirm(flow)
    assert not (settings.worlds_home / "valdoria").exists()
    flow.stop.clear()
    assert confirm(flow) == "valdoria"


@pytest.mark.parametrize("method", ["commit_main", "tag_prompt"])
def test_world_that_cannot_be_saved_is_deleted(flow, settings, repo_cls, monkeypatch, method):
    with_sheet(flow)
    real = getattr(repo_cls, method)

    def refuse(self, arg):
        if method == "commit_main" and arg == "genesis: world sheet":
            return real(self, arg)
        raise OSError("disk full")

    monkeypatch.setattr(repo_cls, method, refuse)
    with pytest.raises(GenesisFailed) as e:
        confirm(flow)
    assert str(e.value) == "The world could not be created: disk full"
    assert not (settings.worlds_home / "valdoria").exists()
    monkeypatch.undo()
    assert flow.sheet == Sheet(SHEET)


def test_failed_push_keeps_the_world(flow, settings, repo_cls, monkeypatch):
    def refuse(self, n):
        raise GitError("git push failed")

    monkeypatch.setattr(repo_cls, "push_prompt", refuse)
    with_sheet(flow)
    assert confirm(flow) == "valdoria"
    assert flow.warning == ("The world is saved, but it could not be pushed to the remote: git push failed "
                            "Push it with git before the next action.")
    w = settings.worlds_home / "valdoria"
    assert repo_cls(w).live_prompts() == [1] and not (w / ".git" / "chronicler" / GENESIS_MARKER).exists()


def test_taken_world_id(flow, settings):
    with_sheet(flow)
    (settings.worlds_home / "valdoria").mkdir(parents=True)
    with pytest.raises(GenesisFailed) as e:
        confirm(flow)
    assert str(e.value) == "A world with this name already exists."
    assert (settings.worlds_home / "valdoria").exists() and flow.client.calls == []
    with pytest.raises(ValueError):
        flow.start(PREMISE)


def test_confirm_without_a_sheet(flow):
    with pytest.raises(ValueError):
        flow.confirm()
