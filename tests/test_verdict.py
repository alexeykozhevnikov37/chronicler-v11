import pytest

from chronicler.index import Index
from chronicler.verdict import validate_verdict


def audit_ok() -> dict:
    return {"mode": "audit", "result": "pass", "violations": [], "mandatory": [], "proposals": [],
            "revivals": [], "canon_changes": [], "inquiries": [], "pending": [],
            "preflight": {"status": "none", "conflicts": []}, "notes": "None."}


def check(d, mode="audit", boundary_ids=()):
    return validate_verdict(d, mode=mode, roles_in_pass=["environment", "economy"],
                            mandatory_ids=set(), index=Index(), boundary_ids=set(boundary_ids))


def test_valid_audit_and_preflight():
    v, errs = check(audit_ok())
    assert errs == [] and v.result == "pass"
    d = audit_ok(); d.update(mode="preflight", preflight={"status": "needs_confirmation", "conflicts": ["d-1"]})
    v, errs = check(d, mode="preflight")
    assert errs == [] and v.preflight["conflicts"] == ["d-1"]
    d.update(preflight={"status": "unclear", "conflicts": []}, notes="It asks a question.")
    v, errs = check(d, mode="preflight")
    assert errs == [] and v.preflight["status"] == "unclear"


@pytest.mark.parametrize("mutate,field", [
    (lambda d: d.update(result="fail"), "result"),
    (lambda d: d.update(result="fail", violations=[{"agent": "arcana", "file": "arcana/x.md",
                                                    "rule": "r", "stands": "s", "fix": "f"}]), "violations[0].agent"),
    (lambda d: d.update(mandatory=[{"id": "D-9", "reflected": True}]), "mandatory"),
    (lambda d: d.update(revivals=[{"id": "ghost", "approved": True, "reason": ""}]), "revivals[0].id"),
    (lambda d: d.update(inquiries=[{"agent": "factions", "boundary": "b-1"}]), "inquiries[0].agent"),
    (lambda d: d.update(proposals=[{"from": "faith", "target": "canon", "accepted": True,
                                    "reason": "", "written": ""}]), "proposals[0].from"),
    (lambda d: d.update(preflight={"status": "accepted", "conflicts": []}), "preflight.status"),
    (lambda d: d.update(mode="preflight"), "mode"),
    (lambda d: d.update(extra=1), "(root)"),
])
def test_invalid_verdicts_named(mutate, field):
    d = audit_ok(); mutate(d)
    v, errs = check(d)
    assert v is None and any(e.startswith(field) for e in errs)


def test_late_inquiry_needs_a_running_agent_and_an_open_boundary():
    d = audit_ok(); d["inquiries"] = [{"agent": "economy", "boundary": "b-1"}]
    v, errs = check(d, boundary_ids={"b-1"})
    assert errs == [] and v.inquiries == d["inquiries"]
    d["inquiries"] = [{"agent": "factions", "boundary": "b-1"}]   # factions did not run
    v, errs = check(d, boundary_ids={"b-1"})
    assert v is None and [e.split(":")[0] for e in errs] == ["inquiries[0].agent"]
    d["inquiries"] = [{"agent": "economy", "boundary": "b-1"}]
    v, errs = check(d, boundary_ids={"b-2"})
    assert v is None and [e.split(":")[0] for e in errs] == ["inquiries[0].boundary"]
    d["inquiries"] = [{"agent": "economy", "event": "evt-T1-eco-1", "boundary": "b-1"}]
    v, errs = check(d, boundary_ids={"b-1"})
    assert v is None and errs


def test_preflight_needs_status():
    d = audit_ok(); d["mode"] = "preflight"
    v, errs = check(d, mode="preflight")
    assert v is None and errs[0].startswith("preflight.status")


def test_preflight_forbids_violations_canon_changes_revivals():
    d = audit_ok()
    d.update(mode="preflight", result="fail", preflight={"status": "declined", "conflicts": []},
             violations=[{"agent": "economy", "file": "f", "rule": "r", "stands": "s", "fix": "x"}],
             canon_changes=[{"file": "f", "action": "added", "id": "i"}],
             revivals=[{"id": "x", "approved": True, "reason": ""}])
    v, errs = check(d, mode="preflight")
    assert v is None
    for f in ("violations", "canon_changes", "revivals"):
        assert any(e.startswith(f + ":") for e in errs)
