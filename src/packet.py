"""The audit packet for the Continuity agent and its mechanical findings (spec §8.2, §9.1)."""
import posixpath
import re
from pathlib import Path

from .calendar import WorldDate
from .canon import expired, orphaned, parse_canon
from .config import AppConfig, Limits
from .entity import EntityError, load_entity
from .gitops import Repo
from .inbox import Inbox
from .index import Index
from .record import CallRecord
from .roles import DOMAIN_ROLES, FOLDER
from .textio import read_text

_TAGS = ("[contradiction]", "[high]")


def call_summary(rec: CallRecord) -> dict:
    brief = rec.brief or {}
    report = rec.report or {}
    log = report.get("log") or ""
    return {
        "name": rec.name, "role": rec.role, "mode": rec.mode,
        "period": brief.get("period"),
        "mandatory": [m["id"] for m in brief.get("mandatory") or []],
        "headline": report.get("headline") or "",
        "report": report.get("report") or "",
        "inquiries": list(report.get("inquiries") or []),
        "tagged_log": [ln for ln in log.split("\n") if any(t in ln for t in _TAGS)],
        "shared_proposals": list(report.get("shared_proposals") or []),
        "read_log": [{"path": r.path, "class": r.cls} for r in rec.reads],
        "merged": list(rec.merged),
        "base": rec.base,
        "commit": rec.commit,
    }


def changed_domains(summaries: list[dict]) -> list[str]:
    merged = {s["role"] for s in summaries
              if any(not p.startswith("observations/") for p in s["merged"])}
    return [r for r in DOMAIN_ROLES if r in merged]


def _canon_files(world: Path) -> list[tuple[str, str]]:
    d = Path(world) / "canon"
    if not d.is_dir():
        return []
    files = sorted(d.glob("*.md"), key=lambda f: (f.name != "general.md", f.name))
    return [(f.name, read_text(f)) for f in files]


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


def _own_id(world: Path, path: str) -> str:
    try:
        return load_entity(Path(world) / path, path).id
    except (EntityError, UnicodeDecodeError, OSError):
        return Path(path).stem


def mechanical_findings(world: Path, index: Index, inbox: Inbox, tick: int, today: WorldDate,
                        limits: Limits, merged: list[str]) -> dict:
    active = set(index.active)
    exp: list[str] = []
    orph: list[str] = []
    pinned: list[str] = []
    for name, text in _canon_files(world):
        f = parse_canon(text, name == "general.md")
        exp += expired(f, today)
        orph += orphaned(f, active)
        pinned += [l.id for l in f.all_lines() if l.source.startswith("pin")]
    mentions = []
    for path in merged:
        p = Path(world) / path
        if not path.endswith(".md") or path.startswith("observations/") or not p.is_file():
            continue
        text = read_text(p)
        own = _own_id(world, path)
        for tid in sorted(index.tombstones):
            if tid != own and re.search(rf"\b{re.escape(tid)}\b", text):
                mentions.append({"path": path, "id": tid})
    return {
        "expired": _unique(exp),
        "orphaned": _unique(orph),
        "tombstone_mentions": mentions,
        "overdue": [{"id": i.id, "to": i.to, "created_tick": i.created_tick}
                    for i in inbox.overdue(tick, limits)],
        "pinned": _unique(pinned),
        "carried": [i.id for i in inbox.items if i.status == "pending" and i.kind == "violation"],
    }


def _target(x) -> str | None:
    if isinstance(x, dict):
        return x.get("to")
    return x if isinstance(x, str) else None


def _targets(world: Path, r, errors: list[dict]) -> list[str]:
    """Ids a record links to or refers to; an unreadable file is reported in `errors`."""
    out = [_target(x) for x in r.links]
    try:
        out += [_target(x) for x in load_entity(Path(world) / r.path, r.path).refs]
    except (EntityError, UnicodeDecodeError, OSError) as e:
        errors.append({"path": r.path, "error": str(e)})
    return [t for t in out if t]


def _index_slice(world: Path, index: Index, merged: list[str]) -> dict:
    errors: list[dict] = []
    chosen = {r.id: r for r in index.active.values() if r.path in merged}
    for r in list(chosen.values()):
        for x in r.links:
            if _target(x) in index.active:
                chosen.setdefault(_target(x), index.active[_target(x)])
    tomb_ids: set[str] = set()
    for r in chosen.values():
        tomb_ids |= {t for t in _targets(world, r, errors) if t in index.tombstones}
    records = [{"id": r.id, "name": r.name, "type": r.type, "owner": r.owner, "status": r.status,
                "region": r.region, "summary": r.summary, "links": r.links, "ongoing": r.ongoing,
                "as_of": r.as_of} for r in sorted(chosen.values(), key=lambda r: r.id)]
    tombs = [{"id": t.id, "name": t.name, "type": t.type, "region": t.region, "fate": t.fate,
              "epitaph": t.epitaph, "ended": t.ended}
             for t in (index.tombstones[i] for i in sorted(tomb_ids))]
    out = {"records": records, "tombstones": tombs}
    if errors:
        out["errors"] = errors
    return out


def build_packet(*, repo: Repo, cfg: AppConfig, world: Path, pass_id: str, period: dict | None,
                 mandatory: list[dict], calls: list[dict], inbox: Inbox, index: Index, tick: int, today: WorldDate) -> dict:
    domain = [c for c in calls if c["role"] != "continuity"]
    wr = cfg.world_rel
    paths = [posixpath.join(wr, f) for f in [*FOLDER.values(), "technology"]]
    keys = ("name", "role", "mode", "period", "mandatory", "headline", "report", "inquiries", "tagged_log",
            "shared_proposals", "read_log")
    out_calls = []
    for c in domain:
        d = {k: c[k] for k in keys}
        d["diff"] = repo.commit_diff(c["commit"], paths) if c.get("commit") else ""
        out_calls.append(d)
    merged = _unique([p for c in domain for p in c["merged"]])
    return {
        "pass": pass_id,
        "period": period,
        "mandatory": list(mandatory),
        "calls": out_calls,
        "pending": [{"id": i.id, "from": i.from_, "to": i.to, "kind": i.kind, "about": i.about,
                     "when": i.when, "text": i.text}
                    for i in inbox.items if i.status == "pending"],
        "index": _index_slice(world, index, merged),
        "findings": mechanical_findings(world, index, inbox, tick, today, cfg.limits, merged),
    }
