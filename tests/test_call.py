import pytest

from chronicler.call import (CallContext, NOTE_REVISION_INVALID, commit_subject, run_agent_call,
                             run_continuity_call)
from chronicler.calendar import Calendar, Period, WorldDate
from chronicler.config import AppConfig, DEFAULT_MODELS, Limits
from chronicler.entity import dump_entity, parse_entity
from chronicler.index import build_index
from chronicler.prompts import role_prompt_name
from chronicler.inbox import Inbox
from chronicler.report import REPORT_SCHEMA
from chronicler.reports import load_report
from chronicler.roles import ROLES
from chronicler.runner import CallFailed
from chronicler.state import State
from tests.fakes import (FakeClient, continuity_with, bump_as_of, observations_entry, quiet_with, report_text,
                         response, scripted_agent, text, tool)

W = ""
OBS = "observations/factions.md"


@pytest.fixture
def ctx(repo, tmp_path):
    prompts = tmp_path / "prompts"
    prompts.mkdir()
    for r in ROLES:
        (prompts / role_prompt_name(r)).write_text(f"ROLE={r}\n", encoding="utf-8")
    (prompts / "Domain-explore-prompt.md").write_text("ROLE=domain EXPLORE\n", encoding="utf-8")
    (prompts / "Continuity-preflight-prompt.md").write_text("ROLE=continuity PREFLIGHT\n", encoding="utf-8")
    for u in ("SI", "US"):
        (prompts / f"Units-{u}.md").write_text(f"UNITS={u}\n", encoding="utf-8")
    cfg = AppConfig(repo=repo.main, agent=repo.agent, world="testia", prompts_dir=prompts,
                    models=dict(DEFAULT_MODELS))
    cal = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
    return CallContext(cfg=cfg, repo=repo, client=None, cal=cal, tick=1,
                       period=Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1)),
                       index=build_index(repo.main / W), inbox=Inbox(), state=State())


def test_call_merges_and_files(ctx):
    ctx.ran[:] = ["environment", "population"]
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with(
        inbox_out=[{"to": "population", "kind": "effect", "about": ["karth-city"], "when": "105-01-01",
                    "text": "Levy of 500 men."}],
        schedule=[{"date": "112-01-01", "about": ["karth"], "what": "Council elections."}])}))
    rec = run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert rec.merged == ["factions/karth.md", OBS] and ctx.repo.call_branches() == []
    assert ctx.repo.last_subject().startswith("[testia] T1 110-01-01 | Factions:")
    assert ctx.inbox.pending_for("population")[0].text == "Levy of 500 men."
    assert ctx.inbox.pending_for("population")[0].source == rec.name
    assert ctx.state.schedule[0]["by"] == "factions" and ctx.index.active["karth"].as_of == "110-01-01"
    assert ctx.ran[-1] == "factions"
    assert rec.report["inbox_out"][0]["to"] == "population" and rec.turns == 2


def test_invalid_report_gets_one_correction(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        response(tool("write_files", {"files": [observations_entry("factions", "110-01-01")]}, "o"), stop="tool_use"),
        response(text("{")), response(text(report_text()))]}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert "Your report is invalid" in ctx.client.calls[2]["messages"][-1]["content"]
    assert all(c["output_config"]["format"] == {"type": "json_schema", "schema": REPORT_SCHEMA}
               for c in ctx.client.calls)


def test_invalid_report_is_logged_with_its_errors(ctx, caplog):
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        response(tool("write_files", {"files": [observations_entry("factions", "110-01-01")]}, "o"), stop="tool_use"),
        response(text("{")), response(text(report_text()))]}))
    with caplog.at_level("WARNING", logger="chronicler"):
        run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    line = next(r.getMessage() for r in caplog.records if "invalid report" in r.getMessage())
    assert "T1-1-factions" in line and "invalid JSON" in line


def test_failed_call_leaves_master_and_folder_clean(ctx):
    head = ctx.repo.head()
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        response(*bump_as_of(f, ["factions/karth.md"], "110-01-01"), stop="tool_use"),
        *[response(text("bad")) for _ in range(Limits().report_corrections + 1)]]}))
    with pytest.raises(CallFailed) as e:
        run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert e.value.reason == "invalid_report"
    assert ctx.repo.head() == head and ctx.repo.call_branches() == []
    assert ctx.repo.is_clean(agent=True)


def _write(files, path, summary):
    e = parse_entity(files[path], path)
    e.as_of = "110-01-01"
    e.summary = summary
    return tool("write_files", {"files": [{"path": path, "content": dump_entity(e)},
                                          observations_entry("factions", "110-01-01")]}, "w" + path)


def test_lint_revision_fixes(ctx):
    def script(files, kw):
        return [response(_write(files, "factions/karth.md", "x" * 300), stop="tool_use"),
                response(text(report_text())),
                response(_write(files, "factions/karth.md", "A grain kingdom."), stop="tool_use"),
                response(text(report_text()))]
    ctx.client = FakeClient(scripted_agent({"factions": script}))
    rec = run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert rec.merged == ["factions/karth.md", OBS] and rec.notes == []
    assert "The lint found these errors" in ctx.client.calls[-2]["messages"][-1]["content"]


def test_invalid_report_after_lint_revision_keeps_earlier_report(ctx):
    def script(files, kw):
        return [response(_write(files, "factions/karth.md", "x" * 300), stop="tool_use"),
                response(text(report_text())),
                response(_write(files, "factions/karth.md", "A grain kingdom."), stop="tool_use"),
                *[response(text("events: [")) for _ in range(Limits().report_corrections + 1)]]
    ctx.client = FakeClient(scripted_agent({"factions": script}))
    rec = run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert rec.notes == [NOTE_REVISION_INVALID]
    assert rec.report["report"] == "Nothing of note." and rec.merged == ["factions/karth.md", OBS]
    assert ctx.index.active["karth"].summary == "A grain kingdom."


def test_invalid_report_after_lint_revision_gets_corrections(ctx):
    def script(files, kw):
        return [response(_write(files, "factions/karth.md", "x" * 300), stop="tool_use"),
                response(text(report_text())),
                response(_write(files, "factions/karth.md", "A grain kingdom."), stop="tool_use"),
                response(text("events: [")),
                response(text(report_text(report="Fixed.")))]
    ctx.client = FakeClient(scripted_agent({"factions": script}))
    rec = run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert rec.notes == [] and "Your report is invalid" in ctx.client.calls[-1]["messages"][-1]["content"]
    assert rec.report["report"] == "Fixed."


def test_requests_are_logged_under_the_call_name(ctx, caplog):
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with()}))
    with caplog.at_level("INFO", logger="chronicler"):
        run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert any(r.getMessage().startswith("request T1-1-factions turn=1") for r in caplog.records)


def test_domain_call_uses_the_domain_token_limit(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with()}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert {c["max_tokens"] for c in ctx.client.calls} == {Limits().domain_max_tokens}


def test_lint_fails_twice_merges_passing_only(ctx):
    def script(files, kw):
        both = lambda: response(_write(files, "factions/karth.md", "x" * 300),
                                *bump_as_of(files, ["factions/velm.md"], "110-01-01"),
                                tool("write_files", {"files": [observations_entry("factions", "110-01-01")]}, "o"),
                                stop="tool_use")
        return [x for _ in range(Limits().lint_revisions + 1) for x in (both(), response(text(report_text())))]
    ctx.client = FakeClient(scripted_agent({"factions": script}))
    own = ["factions/karth.md", "factions/velm.md"]
    rec = run_agent_call(ctx, "factions", {"mode": "tick"}, own, [])
    assert rec.merged == ["factions/velm.md", OBS] and "merged only passing files" in rec.notes[0]
    assert ctx.index.active["karth"].as_of == "100-01-01" and ctx.index.active["velm"].as_of == "110-01-01"


def test_stale_observations_fail_the_call_with_a_clear_message(ctx):
    def script(files, kw):
        stale = lambda: response(*bump_as_of(files, ["factions/karth.md"], "110-01-01"), stop="tool_use")
        return [x for _ in range(Limits().lint_revisions + 1) for x in (stale(), response(text(report_text())))]
    ctx.client = FakeClient(scripted_agent({"factions": script}))
    head = ctx.repo.head()
    with pytest.raises(CallFailed) as e:
        run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert e.value.reason == "observations" and "you did not write your observations file" in e.value.detail
    assert ctx.repo.head() == head and ctx.repo.call_branches() == []
    revision = ctx.client.calls[-2]["messages"][-1]["content"]
    assert "you did not write your observations file" in revision and "write_files" in revision


def test_call_timings_progress_and_log(ctx):
    events = []
    ctx.progress = events.append
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with()}))
    rec = run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert events == [{"kind": "agent", "role": "factions", "mode": "tick"}]
    assert rec.started and rec.seconds >= rec.model_seconds >= 0
    assert ctx.call_log[-1]["name"] == rec.name and ctx.call_log[-1]["merged"] == ["factions/karth.md", OBS]


def test_failed_agent_call_is_logged(ctx):
    events = []
    ctx.progress = events.append
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, k: [response(stop="refusal")]}))
    with pytest.raises(CallFailed):
        run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert events == [{"kind": "agent", "role": "factions", "mode": "tick"}]
    assert ctx.call_log[-1]["failed"] == "refusal" and ctx.call_log[-1]["role"] == "factions"


def test_continuity_call_progress_log_and_failure(ctx):
    events = []
    ctx.progress = events.append
    ctx.client = FakeClient(scripted_agent({"continuity": continuity_with()}))
    _verdict, rec = run_continuity_call(ctx, {"mode": "preflight"}, "preflight", changed_domains=[],
                                        roles_in_pass=[], mandatory_ids=set())
    assert events == [{"kind": "agent", "role": "continuity", "mode": "preflight"}]
    assert rec.started and ctx.call_log[-1]["name"] == rec.name and "failed" not in ctx.call_log[-1]
    ctx.client = FakeClient(scripted_agent({"continuity": lambda f, k: [response(stop="refusal")]}))
    with pytest.raises(CallFailed):
        run_continuity_call(ctx, {"mode": "preflight"}, "preflight", changed_domains=[],
                            roles_in_pass=[], mandatory_ids=set())
    assert ctx.call_log[-1]["failed"] == "refusal" and ctx.call_log[-1]["role"] == "continuity"


def _prompts(tmp_path):
    p = tmp_path / "prompts"
    p.mkdir()
    for r in ROLES:
        (p / role_prompt_name(r)).write_text(f"ROLE={r}\n", encoding="utf-8")
    (p / "Domain-explore-prompt.md").write_text("EXPLORE\n", encoding="utf-8")
    (p / "Continuity-preflight-prompt.md").write_text("PREFLIGHT\n", encoding="utf-8")
    return p


def test_explore_call_uses_the_explore_prompt_for_every_domain_role(tmp_path):
    from chronicler.call import load_system_prompt
    from chronicler.roles import DOMAIN_ROLES
    p = _prompts(tmp_path)
    for role in DOMAIN_ROLES:
        assert load_system_prompt(p, role, "explore") == "EXPLORE\n"


def test_preflight_call_uses_the_preflight_prompt(tmp_path):
    from chronicler.call import load_system_prompt
    assert load_system_prompt(_prompts(tmp_path), "continuity", "preflight") == "PREFLIGHT\n"


def test_other_modes_use_the_role_prompt_alone(tmp_path):
    from chronicler.call import load_system_prompt
    p = _prompts(tmp_path)
    for role, mode in (("economy", "tick"), ("economy", "revision"), ("continuity", "audit"),
                       ("continuity", "preflight_x"), ("economy", "preflight"), ("continuity", "explore")):
        assert load_system_prompt(p, role, mode) == f"ROLE={role}\n"


@pytest.mark.parametrize("units", ["SI", "US"])
def test_agent_system_prompt_starts_with_the_units_text(ctx, units):
    from dataclasses import replace
    ctx.cfg = replace(ctx.cfg, units=units)
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with()}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert ctx.client.calls[0]["system"][0]["text"].startswith(f"UNITS={units}\n\nROLE=factions")


def test_call_entry_has_dossier_and_failed_reads(ctx):
    brief = {"mode": "tick", "dossier": {"own": [{"path": "factions/karth.md", "reason": "ongoing"}],
                                         "foreign": {"summaries": [], "paths": ["population/karth-city.md"]}}}
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        response(tool("read_files", {"paths": ["factions/missing.md"]}, "r"), stop="tool_use"),
        response(*bump_as_of(f, ["factions/karth.md"], "110-01-01"),
                 tool("write_files", {"files": [observations_entry("factions", "110-01-01")]}, "o"),
                 stop="tool_use"),
        response(text(report_text()))]}))
    run_agent_call(ctx, "factions", brief, ["factions/karth.md"], ["population/karth-city.md"])
    e = ctx.call_log[-1]
    assert e["failed_reads"][0]["path"] == "factions/missing.md"
    assert e["dossier"] == brief["dossier"]["own"] and e["foreign"] == ["population/karth-city.md"]
    assert e["tools"] == {"read_files": 1, "write_files": 2}


def test_failed_call_entry_keeps_failed_reads(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        response(tool("read_files", {"paths": ["factions/missing.md"]}, "r"), stop="tool_use"),
        *[response(text("bad")) for _ in range(Limits().report_corrections + 1)]]}))
    with pytest.raises(CallFailed):
        run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    e = ctx.call_log[-1]
    assert e["failed"] == "invalid_report" and e["failed_reads"][0]["path"] == "factions/missing.md"


def test_call_entries_carry_the_tool_counts(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        response(tool("read_files", {"paths": ["factions/missing.md"]}, "r"), stop="tool_use"),
        *[response(text("bad")) for _ in range(Limits().report_corrections + 1)]]}))
    with pytest.raises(CallFailed):
        run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert ctx.call_log[-1]["tools"] == {"read_files": 1}


def test_failed_call_entry_keeps_the_validation_errors(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": lambda f, kw: [
        *[response(text("bad")) for _ in range(Limits().report_corrections + 1)]]}))
    with pytest.raises(CallFailed):
        run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert "invalid JSON" in ctx.call_log[-1]["failed_detail"]


def test_commit_subject_without_a_headline():
    assert commit_subject("w", "T1", "100-02-01", "economy", "").endswith("Economy: quiet period.")
    assert commit_subject("w", "T1", "100-02-01", "economy", "", mode="revision").endswith("Economy: correction.")
    assert commit_subject("v", "T37", "431-06-30", "economy", "Grain crisis in Karth.") == \
        "[v] T37 431-06-30 | Economy: Grain crisis in Karth."


def test_tick_call_writes_its_report_file(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with(
        headline="Karth raises levies.", report="Karth raised levies on 105-01-01.", entities=["karth"])}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    rf = load_report(ctx.repo.main / W, "factions")
    assert rf.headline == "Karth raises levies." and rf.tick == 1 and rf.entities == ["karth"]
    assert rf.period == {"from": "100-01-02", "to": "110-01-01"}
    assert ctx.repo.last_subject().endswith("Factions: Karth raises levies.")


def test_second_call_appends_a_correction(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with()}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with(
        headline="", report="The levy was 400 men, not 500.", entities=["karth"])}))
    run_agent_call(ctx, "factions", {"mode": "revision"}, [], [], mode="revision")
    rf = load_report(ctx.repo.main / W, "factions")
    assert rf.headline == "Quiet." and rf.text == "Nothing of note."
    assert rf.corrections == ["The levy was 400 men, not 500."] and rf.entities == ["karth"]


def test_zero_time_call_writes_no_report_file(ctx):
    ctx.zero_time = True
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with()}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, ["factions/karth.md"], [])
    assert not (ctx.repo.main / W / "reports").exists()


def test_later_agent_starts_with_earlier_reports(ctx):
    ctx.client = FakeClient(scripted_agent({"factions": quiet_with(), "economy": quiet_with()}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    rec = run_agent_call(ctx, "economy", {"mode": "tick"}, [], [])
    assert "reports/factions.md" in rec.minimal


def _bad_then(bad, good, bad_count=1):
    def script(files, kw):
        return [response(tool("write_files", {"files": [observations_entry("factions", "110-01-01")]}, "o"),
                         stop="tool_use"),
                *[response(text(bad)) for _ in range(bad_count)], response(text(good))]
    return script


@pytest.mark.parametrize("fields", [
    {"entities": ["nope"]},
    {"report": " ".join(["word"] * (Limits().report_words + 1))}])
def test_unknown_entity_or_long_report_fails_after_one_correction(ctx, fields):
    bad = report_text(**fields)
    ctx.client = FakeClient(scripted_agent({"factions": _bad_then(bad, bad, Limits().report_corrections)}))
    with pytest.raises(CallFailed) as e:
        run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert e.value.reason == "invalid_report"
    assert not (ctx.repo.main / W / "reports").exists()


@pytest.mark.parametrize("fields", [
    {"entities": ["nope"]},
    {"report": " ".join(["word"] * (Limits().report_words + 1))}])
def test_one_correction_is_enough_for_unknown_entity_or_long_report(ctx, fields):
    ctx.client = FakeClient(scripted_agent({"factions": _bad_then(report_text(**fields), report_text())}))
    run_agent_call(ctx, "factions", {"mode": "tick"}, [], [])
    assert "Your report is invalid" in ctx.client.calls[2]["messages"][-1]["content"]
    assert load_report(ctx.repo.main / W, "factions").entities == []
