import json
from dataclasses import replace

import pytest

from chronicler.actions import (Declined, InputRejected, IntakeNote, check_span, intake, run_intervene,
                                run_observe, span_words, write_notes)
from chronicler.blocks import Choice
from chronicler.calendar import Span
from chronicler.runner import CallFailed, Stopped
from chronicler.step import StepError
from chronicler.textio import read_text
from tests.fakes import (DECREE, Asker, FakeClient, brief_of, chron_defaults, chron_json, first_brief,
                         intakes, kind_of, payload_of, preflights, quiet_all, role_of, scripted_agent)


def client(app, **script):
    app.client = FakeClient(scripted_agent({**quiet_all(), **chron_defaults(), **script}))


def preflight_briefs(app):
    return [brief_of(c) for c in app.client.calls if role_of(c) == "continuity"
            and brief_of(c).get("mode") == "preflight"]


def test_observe_lets_chronicler_choose_and_clamps(app, monkeypatch):
    events = []
    app.progress = events.append
    client(app, **{"chronicler:span": lambda kw: [chron_json(
        {"years": 2000000, "months": 0, "days": 0, "reason": "quiet"})]})
    monkeypatch.setattr("chronicler.actions.run_step", lambda app, span: span)
    o = run_observe(app, None)
    assert {"kind": "span", "years": 1000000, "months": 0, "days": 0} in events
    assert o.result == Span(1000000, 0, 0)


def test_check_span_huge_value_is_fast_and_refused(app):
    import time
    t = time.monotonic()
    assert check_span(app, Span(years=99999999)) == "The time span is too long"
    assert time.monotonic() - t < 1


def test_span_prompt_payload_has_no_limits(app):
    client(app, **{"chronicler:span": lambda kw: [chron_json({"years": 0, "months": 0, "days": 3, "reason": ""})]})
    run_observe(app, None)
    call = next(c for c in app.client.calls if kind_of(c) == "span")
    assert "limits" not in payload_of(call)


def test_span_choice_zero_is_corrected(app):
    client(app, **{"chronicler:span": lambda kw: [
        chron_json({"years": 0, "months": 0, "days": 0, "reason": ""}),
        chron_json({"years": 0, "months": 0, "days": 3, "reason": ""})]})
    assert run_observe(app, None).result.date == "100-01-04"


def test_check_span_and_words(app):
    assert check_span(app, Span()) == "Choose a span longer than zero."
    assert check_span(app, Span(years=1000001)) == "The time span is too long"
    assert check_span(app, Span(years=1000000)) is None
    assert check_span(app, Span(days=1)) is None
    assert span_words(Span(29, 2, 3)) == "29 years, 2 months and 3 days"
    assert span_words(Span(1, 0, 6)) == "1 year and 6 days" and span_words(Span(months=6)) == "6 months"
    with pytest.raises(StepError):
        run_observe(app, Span(years=1000001))


def test_confirmation_then_cap_then_step(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, canon_decrees=1))
    asker = Asker(Choice(2, "The council abolishes tithes."), Choice(2, "Tithes are paid in grain."))
    client(app, **{
        "continuity": preflights("needs_confirmation", "accepted"),
        "chronicler:intake": intakes(DECREE("Tithes end.", "permanent"),
                                     DECREE("The council abolishes tithes.", "permanent")),
        "chronicler:confirm_block": lambda kw: [chron_json({
            "brief": "Canon says tithes are grain. Abolish them, or change their form?",
            "versions": ["The council abolishes tithes.", "Tithes are paid in silver."],
            "withdraw": "The council debates; nothing changes."})]})
    run_intervene(app, "Tithes end.", Span(years=1), asker)
    assert [b.kind for b in asker.shown] == ["confirm", "cap"]
    item = first_brief(app.client, "economy")["mandatory"][0]
    assert item["text"] == "The council abolishes tithes." and "d-1" in item["replaces"]
    calls = app.client.calls
    confirm = next(c for c in calls if role_of(c) == "chronicler" and kind_of(c) == "confirm_block")
    assert not any("Tithes are paid in silver" in json.dumps(c, default=str) for c in calls[calls.index(confirm) + 1:])


def test_cap_pick_by_text_retries_and_joins_replaces(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, canon_decrees=1))
    asker = Asker(Choice(1, "nonsense"), Choice(1, "d-1"))
    client(app, **{"continuity": preflights("accepted", conflicts=["f-1", "zz-9"]),
                   "chronicler:intake": intakes(DECREE("Tithes end.", "permanent", about=["karth"]))})
    run_intervene(app, "Tithes end.", Span(years=1), asker)
    assert [b.kind for b in asker.shown] == ["cap", "cap"]
    assert asker.shown[1].error == "No standing decree matches that text."
    assert first_brief(app.client, "economy")["mandatory"][0]["replaces"] == ["f-1", "d-1"]


def test_instant_decree_skips_cap_and_filters_conflicts(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, canon_decrees=1))
    client(app, **{"continuity": preflights("accepted", conflicts=["c-1", "zz-9"]),
                   "chronicler:intake": intakes(DECREE("A comet falls.", "instant"))})
    asker = Asker()
    run_intervene(app, "A comet falls.", Span(years=1), asker)
    assert asker.shown == []
    assert first_brief(app.client, "economy")["mandatory"][0]["replaces"] == ["c-1"]


def test_preflight_brief_has_about_status_and_kind(app):
    client(app, **{"continuity": preflights("accepted"),
                   "chronicler:intake": intakes(DECREE("Karth taxes salt.", "timed", "105-01-01", ["karth"]))})
    run_intervene(app, "Karth taxes salt.", Span(years=1), Asker())
    b = preflight_briefs(app)[0]
    assert b["kind"] == "timed" and b["about"] == [{"id": "karth", "status": "active"}]


def test_intake_check_rejects_bad_answers(app):
    client(app, **{"chronicler:intake": lambda kw: [
        chron_json({"decrees": [DECREE("x", "instant", about=["nobody"])], "notes": []}),
        chron_json({"decrees": [], "notes": [{"text": "Name towns in the old tongue.", "replaces": None}]})]})
    got = intake(app, "Name towns in the old tongue.")
    assert got.decrees == [] and got.notes[0].text == "Name towns in the old tongue."
    client(app, **{"chronicler:intake": intakes(DECREE("Tithes end.", "permanent"), note="n")})
    assert intake(app, "Tithes end.", decree_only=True).notes == []


def test_write_notes_keeps_sources_and_numbers_new(app):
    (app.main_world / "world_notes.md").write_text("- [n-01] Old wish. (source: P-0001)\n", encoding="utf-8")
    n = write_notes(app, [IntakeNote("New  wish.\n", None)], 7)
    assert n.content == "- [n-01] Old wish. (source: P-0001)\n- [n-02] New wish. (source: P-0007)\n"
    assert n.summary == "Noted: New wish."


def test_write_notes_replaces_in_place_and_does_not_reuse_ids(app):
    (app.main_world / "world_notes.md").write_text(
        "- [n-01] Old wish. (source: P-0001)\n- [n-04] Other. (source: P-0002)\n", encoding="utf-8")
    n = write_notes(app, [IntakeNote("Better wish.", "n-01"), IntakeNote("Third.", None)], 7)
    assert n.content == ("- [n-01] Better wish. (source: P-0007)\n- [n-04] Other. (source: P-0002)\n"
                         "- [n-05] Third. (source: P-0007)\n")
    assert n.summary == "Note n-01 replaced: Better wish. Noted: Third."


def test_intake_check_keeps_notes_within_caps(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, notes_max=1, note_chars=10))
    (app.main_world / "world_notes.md").write_text("- [n-01] Old wish. (source: P-0001)\n", encoding="utf-8")
    note = lambda text, replaces=None: {"text": text, "replaces": replaces}
    for bad, good in ((note("Far too long a wish.", "n-01"), note("Short.", "n-01")),
                      (note("Short."), note("Merged.", "n-01"))):
        client(app, **{"chronicler:intake": lambda kw: [chron_json({"decrees": [], "notes": [bad]}),
                                                        chron_json({"decrees": [], "notes": [good]})]})
        got = intake(app, "Be short.")
        assert got.notes[0].replaces == "n-01"
        sent = [payload_of(c) for c in app.client.calls if kind_of(c) == "intake"]
        assert len(sent) == 2 and sent[0]["note_limits"] == {"max": 1, "chars": 10}


def test_withdraw_observes_and_keeps_note(app):
    client(app, **{"continuity": preflights("needs_confirmation"),
                   "chronicler:intake": intakes(DECREE("Dragons rise.", "instant"),
                                                note="Name dragons after rivers.")})
    o = run_intervene(app, "Dragons rise; name them after rivers.", Span(years=1),
                      Asker(Choice(4, "Nothing stirs.")))
    assert o.result.tick and o.withdrawn and o.note_summary == "Noted: Name dragons after rivers."
    assert "rivers" in read_text(app.main_world / "world_notes.md")
    assert first_brief(app.client, "economy")["mandatory"] == []


def test_unclear_and_declined_commit_nothing(app):
    head = app.repo.head()
    for status, exc in (("unclear", InputRejected), ("declined", Declined)):
        client(app, **{"continuity": preflights(status, notes="Which?"),
                       "chronicler:intake": intakes(DECREE("x y z.", "instant"), note="n")})
        with pytest.raises(exc, match="Which"):
            run_intervene(app, "x y z", Span(years=1), Asker())
        assert app.repo.head() == head and read_text(app.main_world / "world_notes.md") == ""


def test_stop_while_asking(app):
    client(app, **{"continuity": preflights("needs_confirmation"),
                   "chronicler:intake": intakes(DECREE("Tithes end.", "permanent"))})
    head = app.repo.head()
    with pytest.raises(Stopped):
        run_intervene(app, "Tithes end.", Span(years=1), Asker(raise_=Stopped()))
    assert app.repo.head() == head and app.repo.live_prompts() == [1]


def test_confirm_runs_up_to_the_limit_of_preflights_per_choice(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, confirm_preflights=2))
    client(app, **{"continuity": preflights("needs_confirmation", "needs_confirmation", "accepted"),
                   "chronicler:intake": intakes(DECREE("Tithes end.", "instant"))})
    run_intervene(app, "Tithes end.", Span(years=1), Asker(Choice(2, "Tithes end in spring.")))
    assert len(preflight_briefs(app)) == 3   # the first, then two for the one choice


def test_confirm_retry_shows_notes_and_declined_commits_nothing(app):
    head = app.repo.head()
    asker = Asker(Choice(2, "v1"), Choice(2, "v2"))
    client(app, **{"continuity": preflights("needs_confirmation", "unclear", "accepted", notes="Which tithes?"),
                   "chronicler:intake": intakes(DECREE("Tithes end.", "instant"))})
    run_intervene(app, "Tithes end.", Span(years=1), asker)
    assert asker.shown[1].error == "Which tithes?"
    client(app, **{"continuity": preflights("needs_confirmation", "declined", notes="Impossible."),
                   "chronicler:intake": intakes(DECREE("Tithes end.", "instant"), note="n")})
    head = app.repo.head()
    with pytest.raises(Declined, match="Impossible"):
        run_intervene(app, "Tithes end.", Span(years=1), Asker(Choice(2, "v1")))
    assert app.repo.head() == head and read_text(app.main_world / "world_notes.md") == ""


def test_empty_option_one_is_refused_in_both_blocks(app):
    app.cfg = replace(app.cfg, limits=replace(app.cfg.limits, canon_decrees=1))
    asker = Asker(Choice(1, "  "), Choice(2, "v1"), Choice(1, ""), Choice(5, ""), Choice(2, ""))
    client(app, **{"continuity": preflights("needs_confirmation", "accepted"),
                   "chronicler:intake": intakes(DECREE("Tithes end.", "permanent"))})
    run_intervene(app, "Tithes end.", Span(years=1), asker)
    assert [b.kind for b in asker.shown] == ["confirm", "confirm", "cap", "cap", "cap"]
    assert asker.shown[1].error and asker.shown[3].error and asker.shown[4].error


def test_chronicler_failures_leave_nothing(app):
    bad = lambda kw: [chron_json({"nope": 1})] * (app.env.limits.report_corrections + 1)
    note_intake = intakes(DECREE("Tithes end.", "instant"), note="n")
    cases = [("chronicler:intake", {}), ("chronicler:span", {"chronicler:intake": note_intake})]
    for kind, extra in cases:
        client(app, **{"continuity": preflights("accepted"), **extra, kind: bad})
        head = app.repo.head()
        with pytest.raises(CallFailed):
            run_intervene(app, "Tithes end.", None if kind == "chronicler:span" else Span(years=1), Asker())
        assert app.repo.head() == head and read_text(app.main_world / "world_notes.md") == ""
    client(app, **{"chronicler:span": bad})
    head = app.repo.head()
    with pytest.raises(CallFailed):
        run_observe(app, None)
    assert app.repo.head() == head


def test_intervene_refuses_an_out_of_range_span_before_any_call(app):
    client(app)
    with pytest.raises(StepError, match="The time span is too long"):
        run_intervene(app, "Tithes end.", Span(years=1000001), Asker())
    assert app.client.calls == []
