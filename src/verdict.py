"""Verdict of the Continuity agent: schema and validation (spec 9.1, 9.2)."""
from __future__ import annotations

from dataclasses import dataclass, field

from jsonschema import Draft202012Validator

from .index import Index
from .report import _STR, _STRS, _arr, _obj, _path
from .roles import DOMAIN_ROLES

_BOOL = {"type": "boolean"}


def _enum(*values: str) -> dict:
    return {"type": "string", "enum": list(values)}


VERDICT_SCHEMA: dict = _obj(
    mode=_enum("audit", "preflight"),
    result=_enum("pass", "fail"),
    violations=_arr(_obj(agent=_enum(*DOMAIN_ROLES), file=_STR, rule=_STR, stands=_STR, fix=_STR)),
    mandatory=_arr(_obj(id=_STR, reflected=_BOOL)),
    proposals=_arr(_obj(**{"from": _enum(*DOMAIN_ROLES)}, target=_enum("canon", "technology"),
                        accepted=_BOOL, reason=_STR, written=_STR)),
    revivals=_arr(_obj(id=_STR, approved=_BOOL, reason=_STR)),
    canon_changes=_arr(_obj(file=_STR, action=_enum("added", "deleted", "merged", "replaced", "pinned"),
                            id=_STR)),
    inquiries=_arr(_obj(agent=_enum(*DOMAIN_ROLES), boundary=_STR)),
    pending=_STRS,
    preflight=_obj(status=_enum("accepted", "declined", "unclear", "needs_confirmation", "none"), conflicts=_STRS),
    notes=_STR,
)

_VALIDATOR = Draft202012Validator(VERDICT_SCHEMA)


@dataclass
class Verdict:
    mode: str
    result: str
    violations: list[dict] = field(default_factory=list)
    mandatory: list[dict] = field(default_factory=list)
    proposals: list[dict] = field(default_factory=list)
    revivals: list[dict] = field(default_factory=list)
    canon_changes: list[dict] = field(default_factory=list)
    inquiries: list[dict] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)
    preflight: dict = field(default_factory=lambda: {"status": "none", "conflicts": []})
    notes: str = ""


def _schema_errors(data) -> list[str]:
    found = sorted(_VALIDATOR.iter_errors(data), key=lambda e: [str(p) for p in e.absolute_path])
    return [f"{_path(e.absolute_path)}: {e.message}" for e in found]


def validate_verdict(data: dict, *, mode: str, roles_in_pass: list[str], mandatory_ids: set[str],
                     index: Index, boundary_ids: set[str] = frozenset()) -> tuple[Verdict | None, list[str]]:
    errors = _schema_errors(data)
    if errors:
        return None, errors

    if data["mode"] != mode:
        errors.append(f"mode: must be {mode!r}, not {data['mode']!r}")
    status = data["preflight"]["status"]

    if mode == "audit":
        if (data["result"] == "fail") != bool(data["violations"]):
            errors.append("result: must be 'fail' exactly when violations is non-empty")
        for i, it in enumerate(data["violations"]):
            if it["agent"] not in roles_in_pass:
                errors.append(f"violations[{i}].agent: {it['agent']!r} did not run in this pass "
                              f"({', '.join(roles_in_pass)})")
        for i, it in enumerate(data["proposals"]):
            if it["from"] not in roles_in_pass:
                errors.append(f"proposals[{i}].from: {it['from']!r} did not run in this pass "
                              f"({', '.join(roles_in_pass)})")
        got = {it["id"] for it in data["mandatory"]}
        if got != mandatory_ids:
            missing, extra = sorted(mandatory_ids - got), sorted(got - mandatory_ids)
            errors.append(f"mandatory: ids must equal the mandatory list "
                          f"(missing: {missing}, unexpected: {extra})")
        for i, it in enumerate(data["revivals"]):
            if it["id"] not in index.tombstones:
                errors.append(f"revivals[{i}].id: {it['id']!r} is not a tombstone")
        for i, it in enumerate(data["inquiries"]):
            if it["agent"] not in roles_in_pass:
                errors.append(f"inquiries[{i}].agent: {it['agent']!r} did not run in this pass "
                              f"({', '.join(roles_in_pass)})")
            if it["boundary"] not in boundary_ids:
                errors.append(f"inquiries[{i}].boundary: {it['boundary']!r} is not an open boundary")
        if status != "none":
            errors.append(f"preflight.status: must be 'none' in an audit, not {status!r}")
    else:
        if status == "none":
            errors.append("preflight.status: a preflight needs accepted, declined, unclear or needs_confirmation")
        for name in ("violations", "canon_changes", "revivals"):
            if data[name]:
                errors.append(f"{name}: must be empty in a preflight")

    if errors:
        return None, errors
    return Verdict(**data), []
