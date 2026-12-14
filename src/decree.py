"""Decrees (spec §9.2, §10.5): validation, the decree cap, the mandatory item and the preflight call."""
from dataclasses import dataclass, field
from pathlib import Path

from .brief import about_status, build_continuity_brief
from .calendar import Calendar, WorldDate, parse_date
from .call import CallContext, run_continuity_call
from .canon import CanonLine, parse_canon
from .config import Limits
from .record import CallRecord
from .textio import read_text
from .verdict import Verdict

KINDS = ("instant", "timed", "permanent")


@dataclass
class Decree:
    text: str
    kind: str
    until: str | None
    about: list[str] = field(default_factory=list)


def validate_decree(d: Decree, cal: Calendar, today: WorldDate) -> list[str]:
    errors: list[str] = []
    if not d.text.strip():
        errors.append("the decree text is empty")
    if d.kind not in KINDS:
        errors.append(f"kind must be one of {', '.join(KINDS)}, not {d.kind!r}")
    elif d.kind == "timed":
        try:
            until = parse_date(d.until) if d.until else None
        except ValueError:
            until = None
        if until is None or not cal.valid(until):
            errors.append(f"a timed decree needs a valid calendar date as until, not {d.until!r}")
        elif until <= today:
            errors.append(f"until {d.until} must be later than {today}")
    elif d.until is not None:
        errors.append(f"a {d.kind} decree has no until")
    return errors


def canon_ids(world: Path) -> set[str]:
    out: set[str] = set()
    for p in sorted((Path(world) / "canon").glob("*.md")):
        f = parse_canon(read_text(p), general=p.name == "general.md")
        out.update(l.id for l in f.all_lines())
    return out


def decree_cap_lines(world: Path, limits: Limits) -> list[CanonLine]:
    path = Path(world) / "canon" / "general.md"
    if not path.is_file():
        return []
    lines = parse_canon(read_text(path), general=True).sections.get("decrees", [])
    return list(lines) if len(lines) >= limits.canon_decrees else []


def mandatory_item(id: str, kind: str, text: str, about: list[str], *, until: str | None = None,
                   boundary: str | None = None, replaces: list[str] = ()) -> dict:
    return {"id": id, "kind": kind, "text": text, "about": list(about), "until": until,
            "boundary": boundary, "replaces": list(replaces)}


def preflight_call(ctx: CallContext, *, text: str, kind: str, about: list[str],
                   world_notes: str, question: str | None = None) -> tuple[Verdict, CallRecord]:
    brief = build_continuity_brief("preflight", world_notes=world_notes, text=text, kind=kind,
                                   about=about_status(ctx.index, about), date=ctx.state.date,
                                   question=question)
    return run_continuity_call(ctx, brief, "preflight", changed_domains=[],
                               roles_in_pass=[], mandatory_ids=set())


def preflight(ctx: CallContext, *, text: str, kind: str, about: list[str], world_notes: str) -> Verdict:
    return preflight_call(ctx, text=text, kind=kind, about=about, world_notes=world_notes)[0]


@dataclass
class Answer:
    """An Inquiry answer: `define` (the user's text or a chosen definition) or `veto` (the chosen option 4)."""
    kind: str
    text: str
