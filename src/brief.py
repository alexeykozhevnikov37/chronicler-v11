"""Brief for a domain agent (spec §8.1)."""
from .calendar import Calendar, Period, period_dict
from .dossier import Dossier
from .inbox import InboxItem
from .index import Index
from .state import State
from .textio import dump_yaml


def build_brief(*, role: str, mode: str, cal: Calendar, period: Period | None, mandatory: list[dict],
                inbox: list[InboxItem], state: State, world_notes: str,
                dossier: Dossier, recently_ended: list[dict], revision: list[str] | None = None,
                question: str | None = None, date: str | None = None,
                answers: list[dict] | None = None, paused: bool | None = None) -> dict:
    brief = {
        "role": role,
        "mode": mode,
        # Period.start is exclusive; the brief shows the first day inside the period.
        "period": (None if period is None else
                   period_dict(cal, period)),
        "mandatory": mandatory,
        "inbox": [{"id": i.id, "from": i.from_, "kind": i.kind, "about": i.about,
                   "when": i.when, "text": i.text} for i in inbox],
        "open_threads": state.open_threads,
        "last_tick_digest": state.last_tick_digest,
        "world_notes": world_notes,
        "dossier": {
            "own": [{"path": i.path, "reason": i.reason} for i in dossier.own],
            "foreign": {"summaries": dossier.foreign_summaries, "paths": dossier.foreign_paths},
        },
        "recently_ended": recently_ended,
    }
    if revision is not None:
        brief["revision"] = revision
    if question is not None:
        brief["question"] = question
    if date is not None:
        brief["date"] = date
    if answers is not None:
        brief["answers"] = answers
    if paused is not None:
        brief["paused"] = paused
    return brief


def render_brief(brief: dict) -> str:
    return "Your brief:\n\n```yaml\n" + dump_yaml(brief) + "```\n"


def select_recently_ended(index: Index, ended_ids: set[str], role: str,
                          wanted: set[str]) -> list[dict]:
    out = []
    for i in ended_ids:
        t = index.tombstones.get(i)
        if t is not None:
            owner, row = t.owner, {"id": t.id, "name": t.name, "type": t.type,
                                   "fate": t.fate, "ended": t.ended}
        else:
            r = index.active.get(i)
            if r is None:
                continue
            owner, row = r.owner, {"id": r.id, "name": r.name, "type": r.type,
                                   "fate": None, "ended": r.as_of}
        if owner == role or i in wanted:
            out.append(row)
    return sorted(out, key=lambda x: x["id"])


def about_status(index: Index, ids: list[str]) -> list[dict]:
    out = []
    for i in ids:
        r = index.active.get(i)
        if r is not None:
            status = "ended" if r.status == "ended" else "active"
        else:
            status = "tombstone" if i in index.tombstones else "unknown"
        out.append({"id": i, "status": status})
    return out


def build_continuity_brief(mode: str, *, world_notes: str, packet: dict | None = None,
                           text: str | None = None, kind: str | None = None,
                           about: list[dict] | None = None, date: str | None = None,
                           question: str | None = None) -> dict:
    if mode == "audit":
        return {"mode": "audit", **(packet or {}), "world_notes": world_notes}
    asked = {"question": question} if question else {}
    return {"mode": "preflight", "text": text, "kind": kind, **asked, "about": about or [],
            "date": date, "world_notes": world_notes}
