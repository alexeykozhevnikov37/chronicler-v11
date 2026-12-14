from types import SimpleNamespace

import pytest

from chronicler import narrate
from chronicler.calendar import Period, Span, parse_date
from chronicler.decree import Answer
from chronicler.report import Report
from chronicler.reports import write_report
from chronicler.narrate import chronicle_text, end_of_tick, wire
from chronicler.state import load_state
from chronicler.step import answer_inquiry, run_step
from chronicler.textio import load_yaml, read_text
from tests.fakes import (FakeClient, brief_of, chron_defaults, chron_json, payload_of, quiet_all, quiet_with,
                         raise_once, scripted_agent)


def test_end_of_tick_state(app):
    wire(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "economy": quiet_with(headline="The grain fails.", report="The grain fails in Karth."),
        "chronicler:end_of_tick": lambda kw: [chron_json({"digest": "A calm decade.", "open_threads": "Grain.",
            "texture": ["Grain fell by 3 percent."], "used_texture": [], "ongoing_shown": []})]}))
    run_step(app, Span(years=10))
    s = load_state(app.main_world)
    assert s.last_tick_digest == "A calm decade." and s.texture_pool == [
        {"id": "tx-T1-1", "text": "Grain fell by 3 percent.", "added_tick": 1}]
    assert s.ongoing_shown == [{"entity": "border-feud", "what": "raids"}]    # 1 item <= 7: all shown


def test_end_of_tick_gets_the_reports_with_corrections(app):
    wire(app)

    def factions(files, kw):
        if "revision" in brief_of(kw):
            return quiet_with(headline="", report="The levy was 400 men, not 500.", entities=["karth"])(files, kw)
        return quiet_with(headline="Karth raises levies.", report="Karth levied 500 men.")(files, kw)

    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(), "factions": factions,
        "chronicler:followups": lambda kw: [chron_json({"apply_now": ["req-T1-1"], "reason": ""})],
        "conflict": quiet_with(inbox_out=[{"to": "factions", "kind": "effect", "about": ["karth"],
            "when": "105-01-01", "text": "Check the levy."}])}))
    run_step(app, Span(years=10))
    call = next(c for c in app.client.calls if "KIND=end_of_tick" in c["system"][0]["text"])
    payload = payload_of(call)
    assert "events" not in payload
    item = next(i for i in payload["reports"] if i["role"] == "factions")
    assert item == {"role": "factions", "headline": "Karth raises levies.", "report": "Karth levied 500 men.",
                    "entities": ["karth"], "corrections": ["The levy was 400 men, not 500."]}
    assert {i["role"] for i in payload["reports"]} >= {"economy", "factions"}


def test_chronicle_entry_and_facts(app):
    wire(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "economy": quiet_with(headline="The grain fails.", report="The grain fails in Karth."),
        "chronicler:chronicle": lambda kw: [chron_json({"title": "t", "narrative": "N.", "facts_used": ["ghost"]}),
                                            chron_json({"title": "t", "narrative": "The grain failed.",
                                                        "facts_used": ["karth", "c-1"]})]}))
    r = run_step(app, Span(years=10))
    assert chronicle_text(app.main_world, r.prompt) == "The grain failed.\n"
    entry = read_text(app.main_world / f"chronicle/P-{r.prompt:04d}-110-01-01.md")
    fm = load_yaml(entry.split("---")[1])
    assert fm == {"prompts": [r.prompt], "tick": 1, "title": "t",
                  "facts_used": ["karth", "c-1"]}


def test_paused_step_chronicle_covers_both_prompts(app):
    wire(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(), "economy": raise_once("economy")}))
    p = run_step(app, Span(years=10)).prompt
    r = answer_inquiry(app, Answer("define", "The clans rule."))
    fm = load_yaml(read_text(next((app.main_world / "chronicle").glob(f"P-{r.prompt:04d}-*.md"))).split("---")[1])
    assert fm["prompts"] == [p, r.prompt] and fm["tick"] == 1


def _tick(app, pool):
    state = load_state(app.main_world)
    state.texture_pool = pool
    write_report(app.main_world, "economy", 2, None, Report("Rain.", "Rain fell for a week.", ["karth"]))
    ts = SimpleNamespace(tick=2, period=Period(parse_date("100-01-01"), parse_date("105-01-01")),
                         verdict=None)
    return ts, SimpleNamespace(state=state)


def _answer(**fields):
    return chron_json({"digest": "good", "open_threads": "T.", "texture": [], "used_texture": [],
                       "ongoing_shown": [], **fields})


POOL = [{"id": "tx-T1-1", "text": "a", "added_tick": 1}, {"id": "tx-T1-2", "text": "b", "added_tick": 1}]
FEUD = {"entity": "border-feud", "what": "raids"}


def test_texture_lines_get_ids(app):
    ts, ctx = _tick(app, [])
    app.client = FakeClient([_answer(texture=["Rain fell for a week.", "Hail followed."])])
    end_of_tick(app, ts, ctx)
    assert ctx.state.texture_pool == [
        {"id": "tx-T2-1", "text": "Rain fell for a week.", "added_tick": 2},
        {"id": "tx-T2-2", "text": "Hail followed.", "added_tick": 2}]


@pytest.mark.parametrize("bad", [
    {"texture": [""]}, {"texture": ["   "]}, {"texture": ["x" * 201]}, {"texture": ["Hail.", "Hail."]},
    {"texture": ["a"]}, {"texture": [f"Line {i}." for i in range(11)]},
    {"used_texture": ["ghost"]}, {"used_texture": ["tx-T1-1", "tx-T1-1"]}])
def test_texture_checks(app, bad):
    ts, ctx = _tick(app, [dict(t) for t in POOL])
    app.client = FakeClient([_answer(**bad), _answer(texture=["Rain."], used_texture=["tx-T1-1"])])
    end_of_tick(app, ts, ctx)
    assert len(app.client.calls) == 2
    assert [t["id"] for t in ctx.state.texture_pool] == ["tx-T1-2", "tx-T2-1"]
    assert ctx.state.texture_pool[1] == {"id": "tx-T2-1", "text": "Rain.", "added_tick": 2}


@pytest.mark.parametrize("bad", [
    {"ongoing_shown": [{"entity": "x", "what": "y"}]}, {"ongoing_shown": [FEUD, FEUD]}])
def test_end_of_tick_checks_correct_the_answer(app, bad):
    ts, ctx = _tick(app, [dict(t) for t in POOL])
    app.client = FakeClient([_answer(**bad), _answer()])
    end_of_tick(app, ts, ctx)
    assert len(app.client.calls) == 2
    assert "paused" not in payload_of(app.client.calls[0])["context"]["state"]
    assert ctx.state.last_tick_digest == "good"
    assert ctx.state.ongoing_shown == [FEUD]


def test_end_of_tick_many_ongoing_uses_the_models_list(app, monkeypatch):
    items = [{"entity": f"e{i}", "name": f"E{i}", "what": "w", "since": "1-01-01"} for i in range(9)]
    monkeypatch.setattr(narrate, "_ongoing", lambda world: items)
    pick = [{"entity": f"e{i}", "what": "w"} for i in (4, 1, 7)]
    ts, ctx = _tick(app, [])
    app.client = FakeClient([_answer(ongoing_shown=[{"entity": f"e{i}", "what": "w"} for i in range(8)]),
                             _answer(ongoing_shown=pick)])
    end_of_tick(app, ts, ctx)
    assert len(app.client.calls) == 2 and ctx.state.ongoing_shown == pick


def test_chronicle_input_has_reports_and_no_traits(app):
    wire(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "economy": quiet_with(headline="Grain fails.", report="The grain fell by 3 percent.")}))
    run_step(app, Span(years=10))
    call = next(c for c in app.client.calls if "KIND=chronicle" in c["system"][0]["text"])
    payload = payload_of(call)
    assert "traits" not in payload and "events" not in payload
    assert {"role": "economy", "headline": "Grain fails.", "report": "The grain fell by 3 percent.",
            "entities": [], "corrections": []} in payload["reports"]


@pytest.mark.parametrize("bad", ["evt-T1-eco-1", "ghost"])
def test_facts_used_resolves_entities_and_canon_only(app, bad):
    wire(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "economy": quiet_with(headline="The grain fails.", report="The grain fails in Karth."),
        "chronicler:chronicle": lambda kw: [chron_json({"title": "t", "narrative": "N.", "facts_used": ["karth", bad]}),
                                            chron_json({"title": "t", "narrative": "N.", "facts_used": ["karth", "c-1"]})]}))
    r = run_step(app, Span(years=10))
    assert sum("KIND=chronicle" in c["system"][0]["text"] for c in app.client.calls) == 2
    assert chronicle_text(app.main_world, r.prompt) == "N.\n"


def _chronicle_first_message(app, tone, guideline, note=""):
    from dataclasses import replace
    app.cfg = replace(app.cfg, tone=tone, tone_note=note)
    (app.cfg.tone_dir / f"Tone-{tone}.md").write_text(guideline, encoding="utf-8")
    wire(app)
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(),
        "economy": quiet_with(headline="The grain fails.", report="The grain fails in Karth.")}))
    run_step(app, Span(years=10))
    call = next(c for c in app.client.calls if "KIND=chronicle" in c["system"][0]["text"])
    content = call["messages"][0]["content"]
    return content if isinstance(content, str) else content[0]["text"]


def test_chronicle_gets_the_tone_guideline_when_the_file_has_text(app):
    assert _chronicle_first_message(app, "epic", "Sing it.\n").startswith("Tone guideline:\n\nSing it.")


def test_chronicle_gets_no_guideline_from_a_blank_file(app):
    assert not _chronicle_first_message(app, "epic", "\n").startswith("Tone guideline")


def test_chronicle_of_the_other_tone_gets_the_note(app):
    first = _chronicle_first_message(app, "other", "", "Dry and grim")
    assert first.startswith("Tone guideline:\n\nDry and grim\n\nYour input:")
