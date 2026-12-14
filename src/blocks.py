"""Choice blocks the user answers: inquiries, decree confirmations and the decree cap (§10.5, §10.9, §17.5)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import chron
from .canon import CanonLine, parse_canon
from .config import Limits
from .decree import Decree, canon_ids
from .textio import read_text
from .verdict import Verdict

_STR = {"type": "string"}


def _strings(n: int) -> dict:
    return {"type": "array", "items": _STR, "minItems": n, "maxItems": n}


_INQUIRY_SCHEMA = {
    "type": "object", "required": ["brief", "definitions", "does_not_happen"],
    "additionalProperties": False,
    "properties": {"brief": _STR, "definitions": _strings(2), "does_not_happen": _STR}}

_CONFIRM_SCHEMA = {
    "type": "object", "required": ["brief", "versions", "withdraw"], "additionalProperties": False,
    "properties": {"brief": _STR, "versions": _strings(2), "withdraw": _STR}}

_SENTENCE_END = re.compile(r"[.!?](?=\s|$)")


@dataclass
class ChoiceBlock:
    kind: str   # inquiry, confirm or cap
    brief: str
    options: list[str]
    ids: list[str] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ChoiceBlock":
        return cls(d["kind"], d["brief"], list(d["options"]), list(d.get("ids") or []),
                   d.get("error") or "")


@dataclass
class Choice:
    option: int   # 1-4
    text: str


def choice_error(c: Choice) -> str | None:
    if c.option == 1 and not c.text.strip():
        return "Write your answer, or pick another option."
    return None


def check_block(brief: str, options: list[str], limits: Limits) -> list[str]:
    errors = []
    brief = brief.strip()
    n = len(_SENTENCE_END.findall(brief))
    if n > limits.brief_sentences:
        errors.append(f"the brief has {n} sentences; at most {limits.brief_sentences}")
    if not brief.endswith("?"):
        errors.append("the brief must end with a question mark")
    if len(options) != limits.choice_options:
        errors.append(f"there must be exactly {limits.choice_options} options")
    for i, o in enumerate(options, 1):
        if not 1 <= len(o) <= limits.option_chars:
            errors.append(f"option {i} must be 1 to {limits.option_chars} characters")
    if len(set(options)) != len(options):
        errors.append("the options must all be different")
    return errors


def _boundary(world, id: str) -> dict:
    path = world / "canon" / "general.md"
    if path.is_file():
        for line in parse_canon(read_text(path), general=True).all_lines():
            if line.id == id:
                return {"id": id, "text": line.text}
    return {"id": id, "text": ""}


def inquiry_block(app, paused: dict) -> ChoiceBlock:
    limits = app.cfg.limits
    inq = paused["inquiry"]
    world = app.main_world
    payload = {"context": chron.context(world), "question": inq["question"],
               "boundary": _boundary(world, inq["boundary"]), "lead_up": paused["lead_up"]}

    def check(data: dict) -> list[str]:
        return check_block(data["brief"], [*data["definitions"], data["does_not_happen"]], limits)

    data = chron.ask(app.env, "inquiry_block", payload, _INQUIRY_SCHEMA, check=check)
    return ChoiceBlock("inquiry", data["brief"], [*data["definitions"], data["does_not_happen"]])


def confirm_block(app, decree: Decree, verdict: Verdict) -> ChoiceBlock:
    limits = app.cfg.limits
    world = app.main_world
    known = canon_ids(world)
    conflicts = verdict.preflight.get("conflicts") or []
    texts = {l.id: l.text for p in sorted((world / "canon").glob("*.md"))
             for l in parse_canon(read_text(p), general=p.name == "general.md").all_lines()}
    payload = {"context": chron.context(world),
               "decree": {"text": decree.text, "kind": decree.kind, "until": decree.until,
                          "about": decree.about},
               "conflicts": [{"id": c, "text": texts.get(c, "") if c in known else ""} for c in conflicts],
               "notes": verdict.notes}

    def check(data: dict) -> list[str]:
        return check_block(data["brief"], [*data["versions"], data["withdraw"]], limits)

    data = chron.ask(app.env, "confirm_block", payload, _CONFIRM_SCHEMA, check=check)
    return ChoiceBlock("confirm", data["brief"], [*data["versions"], data["withdraw"]])


def cap_block(decree: Decree, lines: list[CanonLine], limits: Limits) -> ChoiceBlock:
    mine = set(decree.about)
    ranked = sorted(range(len(lines)), key=lambda i: (-len(set(lines[i].about) & mine), i))
    picked = [lines[i] for i in ranked[:limits.choice_options]]
    brief = (f"The world already holds {len(lines)} standing decrees, the most it can keep. "
             "Which one does this decree give way to?")
    return ChoiceBlock("cap", brief, [l.text for l in picked], [l.id for l in picked])


def match_decree(text: str, lines: list[CanonLine]) -> str | None:
    t = text.strip().lower()
    for l in lines:
        if l.id.lower() == t:
            return l.id
    if len(t) >= 3:
        hits = [l.id for l in lines if t in l.text.lower()]
        if len(hits) == 1:
            return hits[0]
    return None
