import yaml

import pytest

from src.actions import (SPAN_TOO_LONG, ZERO_SPAN, Declined, InputRejected, Intake, check_span, choose_span, intake,
                         run_intervene, run_observe, span_words, write_notes)
from src.calendar import Span, parse_date
from src.config import Limits
from src.textio import read_text
from tests.fakes import FakeClient, final, response, tool

L = Limits()


def answer(status="accepted", decree=None, notes=(), reason=""):
    return final({"status": status, "decree": decree,
                  "notes": [{"text": t, "replaces": r} for t, r in notes], "reason": reason})


def chosen(years=0, months=0, days=0):
    return final({"years": years, "months": months, "days": days, "reason": "Much is happening."})


def payload(request):
    return yaml.safe_load(request["messages"][0]["content"].split("```yaml\n")[1].rsplit("```", 1)[0])


def test_check_span():
    assert check_span(L, Span()) == ZERO_SPAN and check_span(L, Span(days=1)) is None
    assert check_span(L, Span(years=1_000_000)) is None
    assert check_span(L, Span(years=1_000_000, days=1)) == SPAN_TOO_LONG
    assert check_span(L, Span(years=1_000_000, months=1)) == SPAN_TOO_LONG
    assert check_span(L, Span(years=1_000_001)) == SPAN_TOO_LONG


@pytest.mark.parametrize("span,message", [
    (Span(months=12_000_000), None),
    (Span(months=12_000_001), SPAN_TOO_LONG),
    (Span(days=360_000_000), None),
    (Span(days=360_000_001), SPAN_TOO_LONG),
    (Span(months=10**18), SPAN_TOO_LONG),
    (Span(days=10**18), SPAN_TOO_LONG),
    (Span(), ZERO_SPAN),
    (Span(days=1), None),
])
def test_check_span_measures_months_and_days_with_the_calendar(app, span, message):
    assert check_span(L, span, app.calendar, parse_date("100-01-01")) == message


@pytest.mark.parametrize("span,words", [(Span(23), "23 years"), (Span(1, 2), "1 year and 2 months")])
def test_span_words(span, words):
    assert span_words(span) == words


def test_intake_accepts_decree_and_notes(app):
    app.client = FakeClient([answer(decree="Karth falls.", notes=[("Dwell on trade.", None)])])
    assert intake(app, "Karth falls. Also dwell on trade.") == Intake("Karth falls.", [("Dwell on trade.", None)])


def test_intake_payload_has_the_five_inputs(app):
    app.client = FakeClient([answer(decree="Karth falls.")])
    intake(app, "Karth falls.")
    sent, = app.client.calls
    data = payload(sent)
    assert set(data) == {"world", "world_notes", "boundaries", "current", "text"}
    assert "name" not in data["world"] and data["world"]["magic"] == "low" and data["text"] == "Karth falls."
    assert data["world_notes"] == read_text(app.world / "world_notes.md")
    assert data["boundaries"] == read_text(app.world / "knowledge" / "boundaries.md")
    assert data["current"] == read_text(app.world / "current.md")


def test_declined_and_unclear(app):
    app.client = FakeClient([answer("declined", reason="No magic exists here."),
                             answer("unclear", reason="Which king?")])
    with pytest.raises(Declined) as declined:
        intake(app, "A wizard rises.")
    assert declined.value.message == "No magic exists here."
    with pytest.raises(InputRejected) as unclear:
        intake(app, "The king.")
    assert unclear.value.message == "Which king?"


def test_accepted_with_nothing_is_unclear(app):
    app.client = FakeClient([answer(decree=" ")])
    with pytest.raises(InputRejected) as e:
        intake(app, "Hm.")
    assert e.value.message == "State what is true in the world, or a standing wish."


def test_bad_note_is_sent_back(app):
    app.client = FakeClient([answer(notes=[("Dwell on trade.", "n-99")]), answer(notes=[("Dwell on trade.", "n-01")])])
    assert intake(app, "Dwell on trade.") == Intake(None, [("Dwell on trade.", "n-01")])
    assert len(app.client.calls) == 2 and "n-99" in app.client.calls[1]["messages"][-1]["content"]


@pytest.mark.parametrize("answered,span", [
    (chosen(), Span(days=1)),
    (chosen(years=2_000_000), Span(years=1_000_000)),
    (chosen(years=1_000_000, days=1), Span(years=1_000_000)),
    (chosen(years=3, months=2, days=1), Span(3, 2, 1)),
    (chosen(months=99_999_999), Span(years=1_000_000)),
    (chosen(days=10**12), Span(years=1_000_000)),
    (chosen(days=10**18), Span(years=1_000_000)),
    (chosen(months=12_000_000), Span(months=12_000_000)),
])
def test_choose_span_clamps_and_emits(app, answered, span):
    events = []
    app.progress = events.append
    app.client = FakeClient([answered])
    assert choose_span(app, None) == span
    assert events == [{"kind": "call", "call": "span"},
                      {"kind": "span", "years": span.years, "months": span.months, "days": span.days}]


def test_choose_span_payload(app):
    app.client = FakeClient([chosen(days=3)])
    choose_span(app, "Karth falls.")
    data = payload(app.client.calls[0])
    assert set(data) == {"world", "world_notes", "current", "chronicle", "decree"}
    assert "name" not in data["world"] and data["world"]["magic"] == "low" and data["decree"] == "Karth falls."
    assert data["chronicle"] == [read_text(app.world / "chronicle" / "P-0001-100-01-01.md")]


def test_write_notes_new_and_replacing(app):
    lines = write_notes(app, [("Dwell on trade.", None), ("Name towns after hills.", "n-01")], 2)
    assert lines == ["Noted: Dwell on trade.", "Note n-01 replaced: Name towns after hills."]
    assert read_text(app.world / "world_notes.md") == (
        "- [n-01] Name towns after hills. (source: P-0002)\n- [n-02] Dwell on trade. (source: P-0002)\n")


def stepped(date):
    """The two responses of a step that ends on `date`."""
    current = f"Current as of {date}.\n\n## Ongoing\n- Karth: besieged by the League since spring\n"
    return [response(tool("write_files", {"files": [{"path": "current.md", "content": current}]}, "w"),
                     stop="tool_use"),
            final({"headline": "A quiet time", "narrative": "Nothing stirred."})]


def test_observe_with_a_span_calls_the_step_only(app):
    app.client = FakeClient(stepped("100-01-04"))
    assert run_observe(app, Span(days=3), None).date == "100-01-04"
    assert [c["kind"] for c in app.call_log] == ["step"]


def test_observe_lets_the_chronicler_choose(app, repo):
    app.client = FakeClient([chosen(months=2), *stepped("100-03-01")])
    result = run_observe(app, None, None)
    assert (result.prompt, result.date) == (2, "100-03-01")
    assert [c["kind"] for c in app.call_log] == ["span", "step"] and repo.live_prompts() == [1, 2]


@pytest.mark.parametrize("span,message", [(Span(), ZERO_SPAN), (Span(years=1_000_001), SPAN_TOO_LONG)])
def test_observe_zero_span_is_rejected_before_any_call(app, repo, span, message):
    app.client = FakeClient([])
    with pytest.raises(InputRejected) as e:
        run_observe(app, span, None)
    assert e.value.message == message and app.client.calls == [] and repo.live_prompts() == [1]


def test_intervene_runs_intake_span_and_step_with_the_decree(app, repo):
    app.client = FakeClient([answer(decree="Karth falls.", notes=[("Dwell on trade.", None)]),
                             chosen(days=3), *stepped("100-01-04")])
    result = run_intervene(app, "Karth falls. Also dwell on trade.", None, None)
    assert result.notes == ["Noted: Dwell on trade."] and result.date == "100-01-04"
    assert [c["kind"] for c in app.call_log] == ["intake", "span", "step"]
    assert payload(app.client.calls[1])["decree"] == "Karth falls."
    assert "=== user text ===\nKarth falls.\n" in app.client.calls[2]["messages"][0]["content"]


def test_intervene_only_notes_runs_as_observe(app):
    app.client = FakeClient([answer(notes=[("Dwell on trade.", None)]), *stepped("100-01-04")])
    result = run_intervene(app, "Dwell on trade.", Span(days=3), None)
    assert result.notes == ["Noted: Dwell on trade."]
    assert "=== user text ===" not in app.client.calls[1]["messages"][0]["content"]


def test_intervene_declined_writes_nothing(app, repo):
    app.client = FakeClient([answer("declined", reason="No magic exists here.")])
    with pytest.raises(Declined):
        run_intervene(app, "A wizard rises.", Span(days=3), None)
    assert len(app.client.calls) == 1 and repo.is_clean() and repo.live_prompts() == [1]
