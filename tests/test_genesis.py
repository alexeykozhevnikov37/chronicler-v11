import copy
import json
import threading
from dataclasses import replace

import pytest

from chronicler.chron import ChronEnv
from chronicler.genesis import GenesisFailed, GenesisFlow, Premise, Question, Sheet
from chronicler.observations import render_observations
from chronicler.roles import DOMAIN_ROLES, FOLDER, owner_of
from chronicler.runner import CallFailed, Stopped
from chronicler.textio import dump_yaml, load_yaml, read_text
from chronicler.world import SHEET_SCHEMA, check_sheet, notes_lines, validate_world_yaml
from chronicler.worlds import GENESIS_MARKER, list_worlds
from chronicler.config import Limits
from tests.conftest import _ent
from tests.fakes import (FakeClient, chron_json, continuity_with, kind_of, payload_of, response,
                         scripted_agent)

MONTHS = [{"name": f"M{i:02d}", "days": 30} for i in range(1, 13)]
SEASONS = [{"name": n, "months": [f"M{i:02d}" for i in range(s, s + 3)]}
           for n, s in (("Spring", 1), ("Summer", 4), ("Autumn", 7), ("Winter", 10))]
SHEET = {"name": "Valdoria", "magic": "low", "magic_notes": "Rare and costly.",
         "prolog": "Karth is a grain kingdom of the lowlands, and the year is 100.",
         "world_notes": ["Name places plainly."], "imagined": [],
         "calendar": {"months": MONTHS, "seasons": SEASONS, "start_date": "100-01-01"}}

TECH_NAMES = ("general", "arcana", "population", "economy", "culture", "factions", "conflicts")
START = "100-01-01"


def seq(*items):
    """A Chronicler script: each response (a correction included) is the next item, the last one repeats."""
    used = []

    def script(kwargs):
        k = sum(1 for m in kwargs["messages"] if m["role"] == "assistant")
        used.append(1)
        return [None] * k + [chron_json(items[min(len(used), len(items)) - 1])]
    return script


def quiet_continuity():
    return {"continuity": continuity_with()}


def _files(d):
    return [{"path": p, "content": c} for p, c in d.items()]


def _world_files():
    out = {"world.yaml": dump_yaml({
        "name": "Valdoria", "magic": "low",
        "magic_notes": "Rare and costly.", "start_date": START,
        "calendar": {"months": MONTHS, "seasons": SEASONS}}),
        "state.yaml": dump_yaml({
            "date": START, "open_threads": "", "last_tick_digest": "", "narration": "",
            "texture_pool": [], "schedule": [], "paused": None,
            "counters": {"tick": 1, "decree": 1, "inquiry": 1}})}
    for n in TECH_NAMES:
        out[f"technology/{n}.yaml"] = "[]\n"
    return out


def _obs(role, date=START):
    return render_observations(date, [f"The {role} figures are steady."])


WORLD_FILES = _files(_world_files())
GENERAL_CANON = (
    "# General canon\n\n## World\n- [c-1] (about: karth) Grain is the wealth of the lowlands. (source: genesis)\n\n"
    "## Boundaries\n- [b-1] (about: velm) TRIPWIRE: who rules the highlands is unknown. (source: genesis)\n\n"
    "## Decrees\n")
ENTITIES = {
    "factions/karth.md": _ent("karth", "Karth", "state", "lowlands", "A grain kingdom.",
                              [{"to": "karth-city", "rel": "capital", "since": "90-01-01"}], []),
    "factions/velm.md": _ent("velm", "Velm", "state", "highlands", "A mountain hold.", [], []),
    "population/karth-city.md": _ent("karth-city", "Karth City", "city", "lowlands", "A large lowland town.", [], []),
    "conflicts/border-feud.md": _ent("border-feud", "Border Feud", "feud", "lowlands", "Raids.",
                                     [{"to": "karth", "rel": "party", "since": "99-01-01"}],
                                     [{"what": "raids", "since": "99-01-01"}])}
ENTITY_FILES = _files(ENTITIES)


def _domain_files(role):
    """The answer of the Genesis call of one domain: its canon file, its observations, its entity files."""
    out = {}
    if role not in ("population", "conflict"):
        out[f"canon/{role}.md"] = f"# {role.capitalize()} canon\n\n"
    out[f"observations/{FOLDER[role]}.md"] = _obs(role)
    out.update({p: c for p, c in ENTITIES.items() if owner_of(p) == role})
    return out


DOMAIN_FILES = {r: _domain_files(r) for r in DOMAIN_ROLES}


@pytest.fixture
def client_for():
    return lambda script: FakeClient(scripted_agent(script))


@pytest.fixture
def existing_world(settings, world, repo_cls):
    import shutil
    home = settings.worlds_home
    r = repo_cls.init(home / "testia", home / ".agents" / "testia")
    shutil.copytree(world, r.main, dirs_exist_ok=True)
    r.commit_main("genesis")
    r.tag_prompt(1)


def domain_script(role, **tweaks):
    """The Genesis answer of `role`, with `tweaks` (path -> content, None removes the path) applied."""
    files = {**DOMAIN_FILES[role], **tweaks}
    return seq({"files": _files({p: c for p, c in files.items() if c is not None})})


def full_script(**over):
    return {**quiet_continuity(), "chronicler:genesis-turn": seq({"question": None, "sheet": SHEET}),
            "chronicler:genesis-world": seq({"files": WORLD_FILES}),
            **{f"chronicler:genesis-{r}": domain_script(r) for r in DOMAIN_ROLES},
            "chronicler:genesis-general-canon": seq({"files": [{"path": "canon/general.md",
                                                                "content": GENERAL_CANON}]}),
            **over}


def flow_of(settings, client_for, script, image=None, **premise):
    flow = GenesisFlow(settings, client_for(script), print, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", image, **premise))
    return flow


def gone(settings):
    return (not (settings.worlds_home / "valdoria").exists()
            and not (settings.worlds_home / ".agents" / "valdoria").exists())


def test_questions_capped_then_sheet(settings, client_for):
    turns = [{"question": f"Q{i}?", "sheet": None} for i in range(1, 4)] + [{"question": None, "sheet": SHEET}]
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq(*turns)}), print, threading.Event())
    step = flow.start(Premise("Valdoria", "A grain world.", None))
    for _ in range(3):
        assert isinstance(step, Question)
        step = flow.answer("Yes.")
    assert isinstance(step, Sheet)
    assert payload_of(flow.client.calls[-1])["may_ask"] is False
    assert payload_of(flow.client.calls[0])["may_ask"] is True and isinstance(flow.env, ChronEnv)


def test_deny_never_sends_old_sheet(settings, client_for):
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq(
        {"question": None, "sheet": SHEET}, {"question": None, "sheet": {**SHEET, "prolog": "Second."}})}),
        print, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", None))
    flow.deny("Make it grim.")
    p = payload_of(flow.client.calls[-1])
    assert p["changes"] == ["Make it grim."] and "sheet" not in p and SHEET["prolog"] not in json.dumps(p)


@pytest.mark.parametrize("name", ["", "???", "Testia!"])
def test_bad_names_refused_before_calls(settings, existing_world, client_for, name):
    flow = GenesisFlow(settings, client_for({}), print, threading.Event())
    with pytest.raises(ValueError):
        flow.start(Premise(name, "x", None))
    assert flow.client.calls == []


def test_blank_input_refused(settings, client_for):
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq({"question": "Q?", "sheet": None})}),
                       print, threading.Event())
    with pytest.raises(ValueError):
        flow.start(Premise("Valdoria", "  ", None))
    flow.start(Premise("Valdoria", "A grain world.", None))
    for bad in ("", "  "):
        with pytest.raises(ValueError):
            flow.answer(bad)
    assert len(flow.client.calls) == 1


def test_confirm_creates_world(settings, client_for, repo_cls):
    flow = flow_of(settings, client_for, full_script(), ("image/png", b"\x89PNG"))
    wid = flow.confirm()
    r = repo_cls(settings.worlds_home / wid, settings.worlds_home / ".agents" / wid)
    w = r.main
    assert r.live_prompts() == [1] and (w / "genesis/map.png").exists() and (w / "ticks/P-0001-genesis.md").exists()
    assert read_text(next((w / "chronicle").glob("P-0001-*.md"))).endswith(SHEET["prolog"] + "\n")
    assert not (r.local_dir / GENESIS_MARKER).exists() and [x.id for x in list_worlds(settings)] == ["valdoria"]
    assert read_text(w / "world_notes.md") == "- [n-01] Name places plainly. (source: P-0001)\n"
    assert (w / "index.yaml").exists() and (r.agent / "world.yaml").exists()
    assert r.last_subject() == "[valdoria] P1 100-01-01 | genesis"
    assert load_yaml(read_text(w / "ticks/P-0001-genesis.md").split("---\n")[1])["paused"] is False
    assert b"\r" not in (w / "canon/general.md").read_bytes()


def test_genesis_writes_empty_inbox(settings, client_for):
    from chronicler.inbox import load_inbox
    wid = flow_of(settings, client_for, full_script()).confirm()
    w = settings.worlds_home / wid
    assert (w / "inbox.yaml").exists() and load_inbox(w).items == []


def test_record_holds_answers_and_changes_but_not_denied_sheets(settings, client_for):
    grim = {**SHEET, "magic_notes": "Grim and costly.", "world_notes": []}
    grim_files = _world_files()
    grim_files["world.yaml"] = grim_files["world.yaml"].replace("Rare and costly.", "Grim and costly.")
    epic = {**SHEET}
    script = full_script(**{"chronicler:genesis-world": seq({"files": _files(grim_files)}),
                            "chronicler:genesis-turn": seq(
        {"question": "Magic?", "sheet": None}, {"question": None, "sheet": epic},
        {"question": None, "sheet": grim})})
    flow = flow_of(settings, client_for, script, ("image/png", b"\x89PNG"))
    flow.answer("Low.")
    flow.deny("Make it grim.")
    wid = flow.confirm()
    w = settings.worlds_home / wid
    qs = read_text(w / "genesis/questions.md")
    assert qs.index("Magic?") < qs.index("Low.") < qs.index("Make it grim.")
    assert load_yaml(read_text(w / "genesis/sheet.yaml"))["magic_notes"] == "Grim and costly."
    assert "A grain world." in read_text(w / "genesis/premise.md") and "Rare and costly." not in read_text(w / "genesis/sheet.yaml")
    world_call = next(c for c in flow.client.calls if kind_of(c) == "genesis-world")
    assert payload_of(world_call)["sheet"]["magic_notes"] == "Grim and costly."
    assert "Rare and costly." not in json.dumps(payload_of(world_call))
    assert world_call["messages"][0]["content"][1]["type"] == "image"
    assert read_text(w / "world_notes.md") == ""


def test_confirm_failure_cleans_up(settings, client_for):
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq({"question": None, "sheet": SHEET}),
        "chronicler:genesis-world": seq({"files": []}, {"files": []})}), print, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", None))
    with pytest.raises(GenesisFailed):
        flow.confirm()
    assert gone(settings) and flow.sheet is not None


def test_stop_cleans_up_and_reraises(settings, client_for):
    stop = threading.Event()
    flow = GenesisFlow(settings, client_for(full_script()), print, stop)
    flow.start(Premise("Valdoria", "A grain world.", None))
    stop.set()
    with pytest.raises(Stopped):
        flow.confirm()
    assert gone(settings)


def _late_karth():
    """The factions answer with a link dated after the start date: only the lint of the whole world sees it."""
    return domain_script("factions", **{"factions/karth.md": ENTITIES["factions/karth.md"].replace(
        "since: 90-01-01", "since: 150-01-01")})


def _fix_payload(flow):
    return payload_of(next(c for c in flow.client.calls if kind_of(c) == "genesis-fix"))


def test_lint_errors_get_one_fix(settings, client_for):
    fixed = [{"path": "factions/karth.md", "content": ENTITIES["factions/karth.md"]}]
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-factions": _late_karth(), "chronicler:genesis-fix": seq({"files": fixed})}))
    wid = flow.confirm()
    fix = _fix_payload(flow)
    assert [f["path"] for f in fix["files"]] == ["factions/karth.md", "observations/factions.md"]
    assert "150-01-01" in fix["files"][0]["content"]
    assert any("150-01-01" in e for e in fix["errors"])
    assert "150-01-01" not in read_text(settings.worlds_home / wid / "factions/karth.md")


def test_lint_still_failing_after_the_fix_cleans_up(settings, client_for):
    late = [{"path": "factions/karth.md",
             "content": ENTITIES["factions/karth.md"].replace("since: 90-01-01", "since: 150-01-01")}]
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-factions": _late_karth(), "chronicler:genesis-fix": seq({"files": late})}))
    with pytest.raises(GenesisFailed, match="150-01-01"):
        flow.confirm()
    assert gone(settings)


def test_audit_violations_get_one_fix(settings, client_for):
    violation = {"agent": "factions", "file": "factions/velm.md", "rule": "Velm rules the highlands",
                 "stands": "the highlands are unruled", "fix": "drop the claim"}
    velm = [{"path": "factions/velm.md",
             "content": _ent("velm", "Velm", "state", "highlands", "A hold with no ruler.", [], [])}]
    flow = flow_of(settings, client_for, full_script(**{
        "continuity": continuity_with(audit={"violations": [violation]}),
        "chronicler:genesis-fix": seq({"files": velm})}))
    wid = flow.confirm()
    fix = _fix_payload(flow)
    assert "Velm rules the highlands" in fix["errors"][0]
    # the file that is named, and the observations of the domain that owns it
    assert [f["path"] for f in fix["files"]] == ["factions/velm.md", "observations/factions.md"]
    assert "no ruler" in read_text(settings.worlds_home / wid / "factions/velm.md")


def test_a_violation_naming_a_path_outside_the_world_reads_nothing(settings, client_for):
    settings.worlds_home.mkdir(parents=True, exist_ok=True)
    (settings.worlds_home / "outside.md").write_text("SECRET\n", encoding="utf-8")
    violation = {"agent": "factions", "file": "../outside.md", "rule": "a stray file",
                 "stands": "nothing", "fix": "drop it"}
    flow = flow_of(settings, client_for, full_script(**{
        "continuity": continuity_with(audit={"violations": [violation]}),
        "chronicler:genesis-fix": seq({"files": []})}))
    flow.confirm()
    assert "SECRET" not in str(_fix_payload(flow))


def test_the_fix_may_move_a_figure_into_the_observations(settings, client_for):
    violation = {"agent": "factions", "file": "canon/factions.md", "rule": "a headcount in canon",
                 "stands": "canon holds no figures", "fix": "move it to the observations"}
    moved = [{"path": "canon/factions.md", "content": "# Factions canon\n\n"},
             {"path": "observations/factions.md", "content": render_observations(START, ["Karth has 9 clans."])}]
    flow = flow_of(settings, client_for, full_script(**{
        "continuity": continuity_with(audit={"violations": [violation]}),
        "chronicler:genesis-fix": seq({"files": moved})}))
    wid = flow.confirm()
    assert [f["path"] for f in _fix_payload(flow)["files"]] == ["canon/factions.md", "observations/factions.md"]
    assert "9 clans" in read_text(settings.worlds_home / wid / "observations/factions.md")


def test_world_files_must_match_the_sheet_and_layout(settings, client_for):
    wrong = _world_files()
    wrong["world.yaml"] = wrong["world.yaml"].replace("magic: low", "magic: high")
    flow = flow_of(settings, client_for, full_script(**{"chronicler:genesis-world": seq({"files": _files(wrong)})}))
    with pytest.raises(GenesisFailed, match="magic"):
        flow.confirm()
    assert gone(settings)


def test_check_sheet():
    lim = Limits()
    assert check_sheet(SHEET, "Valdoria", lim) == []
    bad = copy.deepcopy(SHEET)
    bad["name"] = "Other"
    bad["prolog"] = " "
    bad["world_notes"] = ["x"] * (lim.notes_max + 1) + ["y" * (lim.note_chars + 1)]
    bad["calendar"]["start_date"] = "100-13-01"
    bad["calendar"]["seasons"] = [{"name": "Spring", "months": ["Nope"]}]
    text = "\n".join(check_sheet(bad, "Valdoria", lim))
    for word in ("name", "prolog", "notes", "start_date", "Nope"):
        assert word in text
    broken = {**SHEET, "calendar": {"months": [], "seasons": [], "start_date": "1-01-01"}}
    assert check_sheet(broken, "Valdoria", lim)
    assert SHEET_SCHEMA["properties"]["magic"]["enum"] == ["none", "low", "medium", "high"]


def test_the_sheet_and_world_yaml_have_no_tone():
    assert "tone" not in SHEET_SCHEMA["properties"] and "tone" not in SHEET_SCHEMA["required"]
    assert "tone" not in _world_files()["world.yaml"]
    assert validate_world_yaml(load_yaml(_world_files()["world.yaml"]), SHEET) == []


def test_world_yaml_has_no_style_and_no_time_scale_limits():
    data = load_yaml(_world_files()["world.yaml"])
    assert "style" not in data and "time_scale_limits" not in data
    assert validate_world_yaml(data, SHEET) == []


def test_validate_world_yaml():
    data = load_yaml(_world_files()["world.yaml"])
    assert validate_world_yaml(data, SHEET) == []
    for key, value, word in (("magic", "high", "magic"), ("prolog", "x", "prolog"), ("start_date", "101-01-01", "start_date"),
                             ("calendar", {"months": MONTHS[:6], "seasons": []}, "calendar")):
        assert word in "\n".join(validate_world_yaml({**data, key: value}, SHEET)), key
    assert validate_world_yaml({k: v for k, v in data.items() if k != "prolog"}, SHEET) == []
    assert validate_world_yaml({**data, "style": "x", "time_scale_limits": {}}, SHEET) == []


def test_notes_lines():
    assert notes_lines(["a", "b"]) == "- [n-01] a (source: P-0001)\n- [n-02] b (source: P-0001)\n"
    assert notes_lines([]) == ""


def test_start_cleans_an_unfinished_folder_of_the_same_name(settings, client_for, repo_cls):
    half = repo_cls.init(settings.worlds_home / "valdoria", settings.worlds_home / ".agents" / "valdoria")
    (half.local_dir / GENESIS_MARKER).write_text("", encoding="utf-8")
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq({"question": None, "sheet": SHEET})}),
                       print, threading.Event())
    assert isinstance(flow.start(Premise("Valdoria", "A grain world.", None)), Sheet)
    assert not (settings.worlds_home / "valdoria").exists()


def test_deny_restarts_the_question_count(settings, client_for):
    turns = ([{"question": f"Q{i}?", "sheet": None} for i in range(1, 4)] + [{"question": None, "sheet": SHEET}]
             + [{"question": f"R{i}?", "sheet": None} for i in range(1, 4)] + [{"question": None, "sheet": SHEET}])
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq(*turns)}), print, threading.Event())
    step = flow.start(Premise("Valdoria", "A grain world.", None))
    for _ in range(3):
        step = flow.answer("Yes.")
    assert isinstance(step, Sheet)
    step = flow.deny("Change it.")
    assert payload_of(flow.client.calls[-1])["may_ask"] is True and isinstance(step, Question)
    for _ in range(3):
        step = flow.answer("Again.")
    assert isinstance(step, Sheet) and payload_of(flow.client.calls[-1])["may_ask"] is False


def test_failed_turn_rolls_the_flow_back(settings, client_for):
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq(
        {"question": "Q?", "sheet": None},
        *[{"question": None, "sheet": None}] * (settings.limits.report_corrections + 1),
        {"question": None, "sheet": SHEET})}), print, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", None))
    with pytest.raises(CallFailed):
        flow.answer("Yes.")
    assert flow._log == [] and flow._asked == 0 and flow._pending == "Q?"
    assert isinstance(flow.answer("Yes."), Sheet) and payload_of(flow.client.calls[-1])["qa"][0]["answer"] == "Yes."


def test_genesis_writes_the_world_at_the_repository_root(settings, client_for):
    wid = flow_of(settings, client_for, full_script()).confirm()
    root = settings.worlds_home / wid
    assert (root / "world.yaml").is_file() and not (root / "worlds").exists()


def test_confirm_saves_the_call_log(settings, client_for, repo_cls):
    from chronicler.worlds import read_genesis_debug
    wid = flow_of(settings, client_for, full_script()).confirm()
    entries = read_genesis_debug(repo_cls(settings.worlds_home / wid, settings.worlds_home / ".agents" / wid).local_dir)
    calls = {e["call"] for e in entries if e["kind"] == "chronicler"}
    assert {"genesis-world", "genesis-economy", "genesis-general-canon"} <= calls
    assert [e["role"] for e in entries if e["kind"] == "agent"] == ["continuity"]


def test_set_units_reaches_the_next_call(settings, client_for):
    script = {"chronicler:genesis-turn": seq({"question": None, "sheet": SHEET}, {"question": None, "sheet": SHEET})}
    flow = GenesisFlow(settings, client_for(script), print, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", None))
    assert flow.client.calls[0]["system"][0]["text"].startswith("UNITS=SI")
    flow.set_units("US")
    flow.deny("Change the tone.")
    assert flow.client.calls[1]["system"][0]["text"].startswith("UNITS=US")


def _tone_flow(settings, client_for, sheet=SHEET):
    flow = GenesisFlow(settings, client_for({"chronicler:genesis-turn": seq({"question": None, "sheet": sheet})}),
                       print, threading.Event())
    return flow, flow.start(Premise("Valdoria", "A grain world.", None))


def test_genesis_turn_gets_the_tone_guideline(settings, client_for):
    (settings.tone_dir / "Tone-epic.md").write_text("Sing it.\n", encoding="utf-8")
    flow, _ = _tone_flow(replace(settings, tone="epic"), client_for)
    first = flow.client.calls[0]["messages"][0]["content"]
    assert first.startswith("Tone guideline:\n\nSing it.") and "tone" not in payload_of(flow.client.calls[0])
    assert "Tone guideline" not in flow.client.calls[0]["system"][0]["text"]


def test_genesis_turn_without_guideline_file_has_no_guideline(settings, client_for):
    flow, _ = _tone_flow(settings, client_for)
    assert not flow.client.calls[0]["messages"][0]["content"].startswith("Tone guideline")


def test_other_tone_makes_its_note_the_guideline(settings, client_for):
    flow, _ = _tone_flow(replace(settings, tone="other", tone_note="Dry and grim"), client_for)
    assert flow.client.calls[0]["messages"][0]["content"].startswith("Tone guideline:\n\nDry and grim\n\nYour input")


def test_set_tone_reaches_the_next_call(settings, client_for):
    (settings.tone_dir / "Tone-epic.md").write_text("Sing it.\n", encoding="utf-8")
    script = {"chronicler:genesis-turn": seq({"question": None, "sheet": SHEET}, {"question": None, "sheet": SHEET})}
    flow = GenesisFlow(settings, client_for(script), print, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", None))
    assert not flow.client.calls[0]["messages"][0]["content"].startswith("Tone guideline")
    flow.set_tone("epic")
    flow.deny("Change it.")
    assert flow.client.calls[1]["messages"][0]["content"].startswith("Tone guideline:\n\nSing it.")


def test_deny_can_change_description_and_map(settings, client_for):
    script = full_script(**{"chronicler:genesis-turn": seq(
        {"question": None, "sheet": SHEET}, {"question": None, "sheet": SHEET})})
    flow = flow_of(settings, client_for, script)
    new = Premise("Valdoria", "A river world.", ("image/png", b"\x89PNG"))
    flow.deny("", new)
    p = payload_of(flow.client.calls[-1])
    assert p["description"] == "A river world."
    wid = flow.confirm()
    w = settings.worlds_home / wid
    assert "A river world." in read_text(w / "genesis/premise.md") and (w / "genesis/map.png").exists()


def test_deny_cannot_change_the_name(settings, client_for):
    flow = flow_of(settings, client_for, full_script())
    with pytest.raises(ValueError, match="name"):
        flow.deny("x", Premise("Other", "A grain world.", None))
    assert flow.premise.name == "Valdoria" and flow.sheet is not None


def test_deny_with_empty_changes_needs_a_changed_premise(settings, client_for):
    flow = flow_of(settings, client_for, full_script())
    with pytest.raises(ValueError):
        flow.deny("   ")
    with pytest.raises(ValueError):
        flow.deny("", Premise("Valdoria", "A grain world.", None))


def test_failed_deny_keeps_the_old_premise(settings, client_for):
    flow = flow_of(settings, client_for, full_script(**{"chronicler:genesis-turn": seq(
        {"question": None, "sheet": SHEET}, {"question": None, "sheet": None}, {"question": None, "sheet": None})}))
    with pytest.raises(CallFailed):
        flow.deny("", Premise("Valdoria", "A river world.", None))
    assert flow.premise.description == "A grain world."
    assert flow.sheet is not None


def test_check_sheet_imagined_details():
    lim = Limits()
    assert check_sheet({**SHEET, "imagined": []}, "Valdoria", lim) == []
    assert check_sheet({**SHEET, "imagined": ["The Reach has three river-kingdoms."]}, "Valdoria", lim) == []
    too_many = check_sheet({**SHEET, "imagined": ["x"] * (lim.imagined_items + 1)}, "Valdoria", lim)
    assert any("imagined: 41 items, cap is 40" in m for m in too_many)
    long = check_sheet({**SHEET, "imagined": ["y" * (lim.canon_line_chars + 1)]}, "Valdoria", lim)
    assert any(f"imagined[0]: {lim.canon_line_chars + 1} characters, cap is {lim.canon_line_chars}" in m for m in long)
    for bad in ("", "  ", "two\nlines"):
        assert any("imagined[0]: must be one non-empty line" in m
                   for m in check_sheet({**SHEET, "imagined": [bad]}, "Valdoria", lim))
    assert "imagined" in SHEET_SCHEMA["required"]


def test_world_yaml_does_not_need_imagined():
    assert validate_world_yaml(load_yaml(_world_files()["world.yaml"]), {**SHEET, "imagined": ["x"]}) == []
    assert "imagined" not in _world_files()["world.yaml"]


def test_confirm_stores_imagined_in_genesis_sheet(settings, client_for):
    sheet = {**SHEET, "imagined": ["The Reach has three river-kingdoms."]}
    flow = flow_of(settings, client_for, full_script(**{"chronicler:genesis-turn": seq(
        {"question": None, "sheet": sheet})}))
    w = settings.worlds_home / flow.confirm()
    assert load_yaml(read_text(w / "genesis/sheet.yaml"))["imagined"] == ["The Reach has three river-kingdoms."]
    assert "imagined" not in read_text(w / "world.yaml") and "river-kingdoms" not in read_text(w / "world.yaml")


def test_genesis_audit_packet_carries_the_imagined_details(settings, client_for):
    sheet = {**SHEET, "imagined": ["The Reach has three river-kingdoms."]}
    flow = flow_of(settings, client_for, full_script(**{"chronicler:genesis-turn": seq(
        {"question": None, "sheet": sheet})}))
    flow.confirm()
    call = next(c for c in flow.client.calls if "ROLE=continuity" in c["system"][0]["text"])
    first = call["messages"][0]["content"]
    first = first if isinstance(first, str) else first[0]["text"]
    assert "The Reach has three river-kingdoms." in first


# --- Genesis in nine calls -------------------------------------------------------

def _first_turn_kinds(flow):
    """The kinds of the Chronicler calls made, a correction of a call not counted."""
    return [kind_of(c) for c in flow.client.calls
            if kind_of(c) and not any(m["role"] == "assistant" for m in c["messages"])]


def _calls_of(flow, kind):
    return [c for c in flow.client.calls if kind_of(c) == kind]


def _no_magic(settings, client_for, **over):
    world = _world_files()
    world["world.yaml"] = world["world.yaml"].replace("magic: low", "magic: none")
    sheet = {**SHEET, "magic": "none"}
    return flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-turn": seq({"question": None, "sheet": sheet}),
        "chronicler:genesis-world": seq({"files": _files(world)}), **over}))


def test_confirm_makes_the_calls_in_order(settings, client_for):
    flow = flow_of(settings, client_for, full_script())
    flow.confirm()
    kinds = _first_turn_kinds(flow)
    assert kinds[0] == "genesis-turn"
    assert kinds[1:] == ["genesis-world", *(f"genesis-{r}" for r in DOMAIN_ROLES), "genesis-general-canon"]


def test_no_magic_skips_the_arcana_call(settings, client_for):
    flow = _no_magic(settings, client_for)
    w = settings.worlds_home / flow.confirm()
    assert "genesis-arcana" not in _first_turn_kinds(flow)
    assert (w / "canon/arcana.md").is_file() and read_text(w / "canon/arcana.md") == ""
    assert not (w / "observations/arcana.md").exists()
    assert (w / "observations/economy.md").is_file()


def test_world_call_input(settings, client_for):
    flow = flow_of(settings, client_for, full_script())
    flow.confirm()
    p = payload_of(_calls_of(flow, "genesis-world")[0])
    assert set(p) == {"premise", "qa", "changes", "sheet"} and p["premise"] == {"description": "A grain world."}
    assert "name" not in p["sheet"]


def test_name_is_only_a_label_for_every_genesis_call(settings, client_for):
    """No Genesis call is given the name: the turn payload, the premise, the sheet and world.yaml lack it;
    the app puts it into the sheet and into world.yaml, even if the model writes another name."""
    world = _world_files()
    no_name = {k: v for k, v in load_yaml(world["world.yaml"]).items() if k != "name"}
    world["world.yaml"] = dump_yaml(no_name)
    sheet = {**SHEET, "name": "Wrong"}    # the model's own value is replaced by the app
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-turn": seq({"question": None, "sheet": sheet}),
        "chronicler:genesis-world": seq({"files": _files(world)})}))
    assert flow.sheet.data["name"] == "Valdoria"
    w = settings.worlds_home / flow.confirm()
    assert load_yaml(read_text(w / "world.yaml"))["name"] == "Valdoria"
    turn = payload_of(_calls_of(flow, "genesis-turn")[0])
    assert "name" not in turn and turn["description"] == "A grain world."
    for kind in ("genesis-world", *(f"genesis-{r}" for r in DOMAIN_ROLES), "genesis-general-canon"):
        for call in _calls_of(flow, kind):
            assert "Valdoria" not in json.dumps(payload_of(call)), kind


def test_domain_call_gets_earlier_files_and_entity_rows(settings, client_for):
    flow = flow_of(settings, client_for, full_script())
    flow.confirm()
    p = payload_of(_calls_of(flow, "genesis-economy")[0])
    assert set(p) == {"premise", "qa", "changes", "sheet", "files", "entities"}
    paths = [f["path"] for f in p["files"]]
    assert "canon/environment.md" in paths and "observations/population.md" in paths
    assert "world.yaml" in paths and "technology/economy.yaml" in paths
    assert not any(owner_of(x) is not None for x in paths)
    assert "canon/economy.md" not in paths and "observations/factions.md" not in paths
    assert [sorted(r) for r in p["entities"]] == [["folder", "id", "name", "region", "summary", "type"]]
    assert p["entities"][0] == {"id": "karth-city", "name": "Karth City", "type": "city", "folder": "population",
                                "region": "lowlands", "summary": "A large lowland town."}
    first = payload_of(_calls_of(flow, "genesis-environment")[0])
    assert first["entities"] == [] and "world.yaml" in [f["path"] for f in first["files"]]


HELD_CASES = {
    "other-folder": ("economy", {"factions/stray.md": ENTITIES["factions/velm.md"]}, (), "not allowed here"),
    "population-canon": ("population", {"canon/population.md": "# Population canon\n\n"}, (), "canon/population.md"),
    "no-observations": ("economy", {}, ("observations/economy.md",), "missing files: observations/economy.md"),
    "no-canon": ("economy", {}, ("canon/economy.md",), "missing files: canon/economy.md"),
    "wrong-date": ("economy", {"observations/economy.md": _obs("economy", "100-02-01")}, (), "100-01-01"),
    "too-many": ("economy", {f"economy/e{i}.md": _ent(f"e{i}", f"E{i}", "market", "lowlands", "A market.", [], [])
                             for i in range(41)}, (), "41 entity files"),
}


@pytest.mark.parametrize("case", HELD_CASES)
def test_domain_call_is_held_to_its_paths(settings, client_for, case):
    role, extra, drop, fragment = HELD_CASES[case]
    bad = {**DOMAIN_FILES[role], **extra}
    for d in drop:
        bad.pop(d)
    good = _files(DOMAIN_FILES[role])
    flow = flow_of(settings, client_for, full_script(**{
        f"chronicler:genesis-{role}": seq({"files": _files(bad)}, {"files": good})}))
    flow.confirm()
    calls = _calls_of(flow, f"genesis-{role}")
    assert len(calls) == 2 and fragment in json.dumps(calls[1]["messages"][-1])


def test_forty_entity_files_are_allowed(settings, client_for):
    lim = Limits()
    many = {f"economy/e{i}.md": _ent(f"e{i}", f"E{i}", "market", "lowlands", "A market.", [], [])
            for i in range(lim.genesis_entities)}
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-economy": domain_script("economy", **many)}))
    w = settings.worlds_home / flow.confirm()
    assert len(list((w / "economy").glob("*.md"))) == lim.genesis_entities
    assert len(_calls_of(flow, "genesis-economy")) == 1


def test_link_must_point_to_a_known_entity(settings, client_for):
    # border-feud is written by a later call
    early = _ent("velm", "Velm", "state", "highlands", "A mountain hold.",
                 [{"to": "border-feud", "rel": "party", "since": "99-01-01"}], [])
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-factions": seq({"files": _files({**DOMAIN_FILES["factions"], "factions/velm.md": early})},
                                            {"files": _files(DOMAIN_FILES["factions"])})}))
    flow.confirm()
    calls = _calls_of(flow, "genesis-factions")
    assert len(calls) == 2 and "border-feud" in json.dumps(calls[1]["messages"][-1])


def test_link_may_point_to_an_entity_of_the_same_answer(settings, client_for):
    sibling = _ent("velm", "Velm", "state", "highlands", "A mountain hold.",
                   [{"to": "karth", "rel": "rival", "since": "99-01-01"}], [])
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-factions": domain_script("factions", **{"factions/velm.md": sibling})}))
    flow.confirm()
    assert len(_calls_of(flow, "genesis-factions")) == 1


def test_general_canon_call_writes_only_general(settings, client_for):
    good = [{"path": "canon/general.md", "content": GENERAL_CANON}]
    stray = good + [{"path": "canon/economy.md", "content": "# Economy canon\n\n"}]
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-general-canon": seq({"files": stray}, {"files": good})}))
    w = settings.worlds_home / flow.confirm()
    calls = _calls_of(flow, "genesis-general-canon")
    assert len(calls) == 2 and "canon/economy.md: not allowed here" in json.dumps(calls[1]["messages"][-1])
    p = payload_of(calls[0])
    assert set(p) == {"premise", "qa", "changes", "sheet", "files", "entities"} and len(p["entities"]) == 4
    assert "canon/economy.md" in [f["path"] for f in p["files"]]
    assert read_text(w / "canon/general.md") == GENERAL_CANON


def _tech_with(ghost):
    world = _world_files()
    world["technology/economy.yaml"] = dump_yaml([
        {"id": "t-trade", "name": "Trade", "status": "common", "known_by": ["karth", ghost],
         "since": "0-01-01", "requires": [], "notes": "Markets."}])
    return _files(world)


def test_unresolved_ids_go_to_the_fix(settings, client_for):
    fixed = [{"path": "technology/economy.yaml", "content": dump_yaml([
        {"id": "t-trade", "name": "Trade", "status": "common", "known_by": ["karth"],
         "since": "0-01-01", "requires": [], "notes": "Markets."}])}]
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-world": seq({"files": _tech_with("ghost-guild")}),
        "chronicler:genesis-fix": seq({"files": fixed})}))
    wid = flow.confirm()
    fix = _fix_payload(flow)
    assert any("technology/economy.yaml" in e and "ghost-guild" in e for e in fix["errors"])
    assert [f["path"] for f in fix["files"]] == ["technology/economy.yaml"]
    assert "ghost-guild" not in read_text(settings.worlds_home / wid / "technology/economy.yaml")


def test_unresolved_ids_that_stay_unresolved_fail_genesis(settings, client_for):
    same = [{"path": "technology/economy.yaml", "content": next(
        f["content"] for f in _tech_with("ghost-guild") if f["path"] == "technology/economy.yaml")}]
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-world": seq({"files": _tech_with("ghost-guild")}),
        "chronicler:genesis-fix": seq({"files": same})}))
    with pytest.raises(GenesisFailed, match="ghost-guild"):
        flow.confirm()
    assert gone(settings)


def _refusing(times, good):
    """A Chronicler script that refuses its first `times` calls and then gives `good`."""
    seen = []

    def script(kwargs):
        seen.append(1)
        if len(seen) <= times:
            return [response(stop="refusal")]
        return [chron_json(good)]
    return script


def test_failed_genesis_call_is_run_once_more(settings, client_for):
    good = {"files": _files(DOMAIN_FILES["culture"])}
    flow = flow_of(settings, client_for, full_script(**{"chronicler:genesis-culture": _refusing(1, good)}))
    w = settings.worlds_home / flow.confirm()
    assert len(_calls_of(flow, "genesis-culture")) == 2 and (w / "observations/culture.md").is_file()


def test_a_second_failure_of_a_genesis_call_ends_genesis(settings, client_for):
    good = {"files": _files(DOMAIN_FILES["culture"])}
    flow = flow_of(settings, client_for, full_script(**{"chronicler:genesis-culture": _refusing(2, good)}))
    with pytest.raises(GenesisFailed):
        flow.confirm()
    assert len(_calls_of(flow, "genesis-culture")) == 2 and gone(settings)


def test_genesis_calls_use_the_genesis_token_limit(settings, client_for):
    fixed = [{"path": "factions/karth.md", "content": ENTITIES["factions/karth.md"]}]
    flow = flow_of(settings, client_for, full_script(**{
        "chronicler:genesis-factions": _late_karth(), "chronicler:genesis-fix": seq({"files": fixed})}))
    flow.confirm()
    lim = settings.limits
    by_kind = {}
    for c in flow.client.calls:
        if kind_of(c):
            by_kind.setdefault(kind_of(c), set()).add(c["max_tokens"])
    assert set(by_kind) == {"genesis-turn", "genesis-world", *(f"genesis-{r}" for r in DOMAIN_ROLES),
                            "genesis-general-canon", "genesis-fix"}
    assert by_kind.pop("genesis-turn") == {lim.max_tokens}
    assert lim.genesis_max_tokens != lim.max_tokens
    assert all(v == {lim.genesis_max_tokens} for v in by_kind.values())


def test_domain_calls_show_the_waiting_text_of_their_domain(settings, client_for):
    events = []
    flow = GenesisFlow(settings, client_for(full_script()), events.append, threading.Event())
    flow.start(Premise("Valdoria", "A grain world.", None))
    flow.confirm()
    shown = [e["role"] for e in events if e.get("kind") == "agent" and e.get("mode") == "genesis"]
    assert shown == list(DOMAIN_ROLES)
