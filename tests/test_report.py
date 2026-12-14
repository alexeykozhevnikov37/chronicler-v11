import json

import pytest
from jsonschema import Draft202012Validator

from chronicler.calendar import Calendar, Period, WorldDate
from chronicler.config import Limits
from chronicler.report import REPORT_SCHEMA, ReportError, parse_report, validate_report
from chronicler.roles import DOMAIN_ROLES

CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
P = Period(WorldDate(100, 1, 1), WorldDate(110, 1, 1))


LIMITS = Limits()


def ok():
    return {"headline": "The council met.", "report": "The council met on 105-03-10.",
            "entities": ["karth-city"],
            "inbox_done": [], "inbox_out": [], "schedule": [], "shared_proposals": [],
            "inquiries": [], "log": "nothing odd"}


def out(**kw):
    d = {"to": "economy", "kind": "effect", "about": [], "when": "105-01-01", "text": "x"}
    d.update(kw)
    return d


def validate(d, mode="tick", period=P, known_ids=None):
    return validate_report(d, mode=mode, period=period, cal=CAL,
                           ran_before=["environment", "population", "economy", "culture"],
                           pending_ids={"req-T1-1"}, limits=LIMITS, known_ids=known_ids)


def test_parse_json():
    assert parse_report('  {"log": "a"}\n')["log"] == "a"
    with pytest.raises(ReportError, match="invalid JSON"):
        parse_report("{")
    with pytest.raises(ReportError):
        parse_report("```json\n{}\n```")
    with pytest.raises(ReportError):
        parse_report("[1]")
    with pytest.raises(ReportError):
        parse_report("log: a")


def test_valid_report():
    d = ok()
    d["inbox_out"] = [out(to="population", about=["karth-city"], text="Levy raised.")]
    r, errs = validate(d)
    assert errs == [] and r.inbox_out[0]["to"] == "population" and set(r.inbox_out[0]) == {"to", "kind", "about", "when", "text"}
    assert r.schedule == [] and r.log == "nothing odd"


def _walk(schema):
    if isinstance(schema, dict):
        yield schema
        for v in schema.values():
            yield from _walk(v)
    elif isinstance(schema, list):
        for v in schema:
            yield from _walk(v)


def test_schema_is_valid_and_strict():
    Draft202012Validator.check_schema(REPORT_SCHEMA)
    objects = [s for s in _walk(REPORT_SCHEMA) if s.get("type") == "object"]
    assert len(objects) == 6
    for s in objects:
        assert s["additionalProperties"] is False
        assert sorted(s["required"]) == sorted(s["properties"])
    assert REPORT_SCHEMA["properties"]["inbox_out"]["items"]["properties"]["to"]["enum"] == list(DOMAIN_ROLES)
    banned = {"minimum", "maximum", "minLength", "maxLength", "pattern", "format"}
    assert not any(banned & set(s) for s in _walk(REPORT_SCHEMA))


@pytest.mark.parametrize("mutate,prefix", [
    (lambda d: d.pop("log"), "(root)"),
    (lambda d: d.update(bogus=1), "(root)"),
    (lambda d: d.update(log=["a"]), "log"),
    (lambda d: d.update(inbox_out=[out(to="Population")]), "inbox_out[0].to"),
    (lambda d: d.update(inbox_out=[out(kind="other")]), "inbox_out[0].kind"),
    (lambda d: d.update(inbox_out=[{k: v for k, v in out().items() if k != "text"}]), "inbox_out[0]"),
    (lambda d: d.update(inbox_out=[out(urgent=True)]), "inbox_out[0]"),
    (lambda d: d.update(inbox_out=[out(source="")]), "inbox_out[0]"),
    (lambda d: d.update(inbox_done=[{"id": ["req-T1-1"], "result": "done", "note": ""}]), "inbox_done[0].id"),
    (lambda d: d.update(inbox_done=[{"id": "req-T1-1", "result": "maybe", "note": "x"}]), "inbox_done[0].result"),
    (lambda d: d.update(shared_proposals=[{"target": "law", "text": "x", "reason": "y"}]), "shared_proposals[0].target"),
    (lambda d: d.update(events=[]), "(root)"),
])
def test_schema_errors_have_paths(mutate, prefix):
    d = ok()
    mutate(d)
    r, errs = validate(d)
    assert r is None and any(e.startswith(prefix + ":") for e in errs), errs


def test_all_schema_errors_collected_and_semantics_skipped():
    d = ok()
    d["log"] = 5
    d["headline"] = ["x"]
    r, errs = validate(d)
    assert r is None and len(errs) == 2


@pytest.mark.parametrize("mutate,field", [
    (lambda d: d.update(inbox_done=[{"id": "req-T1-9", "result": "done", "note": ""}]), "inbox_done[0].id"),
    (lambda d: d.update(inbox_done=[{"id": "req-T1-1", "result": "rejected", "note": ""}]), "inbox_done[0].note"),
    (lambda d: d.update(inbox_out=[out(to="conflict")]), "inbox_out[0].to"),
    (lambda d: d.update(inbox_out=[out(to="arcana")]), "inbox_out[0].to"),
    (lambda d: d.update(inbox_out=[out(when="105-13-01")]), "inbox_out[0].when"),
    (lambda d: d.update(inbox_out=[out(text=" ")]), "inbox_out[0].text"),
    (lambda d: d.update(schedule=[{"date": "109-01-01", "about": [], "what": "x"}]), "schedule[0].date"),
    (lambda d: d.update(schedule=[{"date": "112-01-01", "about": [], "what": ""}]), "schedule[0].what"),
    (lambda d: d.update(shared_proposals=[{"target": "canon", "text": "", "reason": "y"}]), "shared_proposals[0].text"),
    (lambda d: d.update(shared_proposals=[{"target": "canon", "text": "x", "reason": ""}]), "shared_proposals[0].reason"),
    (lambda d: d.update(inquiries=[{"question": "", "boundary": "b"}]), "inquiries[0].question"),
])
def test_semantic_errors_named(mutate, field):
    d = ok()
    mutate(d)
    r, errs = validate(d)
    assert r is None and any(e.startswith(field + ":") for e in errs), errs


def test_later_schedule_and_proposals_pass():
    d = ok()
    d["schedule"] = [{"date": "112-01-01", "about": ["x"], "what": "Harvest"}]
    d["shared_proposals"] = [{"target": "canon", "text": "t", "reason": "r"}]
    d["inquiries"] = [{"question": "q?", "boundary": "b"}]
    r, errs = validate(d)
    assert errs == [] and len(r.schedule) == 1 and len(r.inquiries) == 1


def test_explore_allows_an_empty_headline():
    d = ok(); d["headline"] = ""
    assert validate(d, mode="explore", period=None)[1] == []


def test_report_roundtrips_through_json():
    r, errs = validate(parse_report(json.dumps(ok())))
    assert errs == []


def _first_error(d, **kw):
    r, errs = validate(d, **kw)
    assert r is None
    return errs[0]


def test_report_fields_are_checked():
    d = ok(); d["report"] = " ".join(["word"] * (LIMITS.report_words + 1))
    assert "report: " in _first_error(d)
    d = ok(); d["report"] = " ".join(["word"] * LIMITS.report_words)
    assert validate(d)[1] == []
    d = ok(); d["headline"] = "x" * (LIMITS.headline_chars + 1)
    assert "headline" in _first_error(d)
    d = ok(); d["headline"] = "two\nlines"
    assert "headline" in _first_error(d)
    d = ok(); d["report"] = "  "
    assert "report" in _first_error(d)
    d = ok(); d["headline"] = ""
    assert "headline" in _first_error(d)
    d = ok(); d["headline"] = ""
    assert validate(d, mode="explore", period=None)[1] == []


def test_entities_are_checked():
    d = ok(); d["entities"] = ["karth-city", "new-one"]
    assert "'new-one'" in _first_error(d, known_ids={"karth-city"})
    assert validate(d, known_ids={"karth-city", "new-one"})[1] == []
    d = ok(); d["entities"] = ["karth-city", "karth-city"]
    assert "twice" in _first_error(d, known_ids={"karth-city"})
