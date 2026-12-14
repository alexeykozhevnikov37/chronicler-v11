"""Dossier rule (spec §10.4)."""
import re
from dataclasses import dataclass, field

from .calendar import Calendar, WorldDate, parse_date
from .config import Limits
from .index import Index, Record

_UNPARSEABLE = (10 ** 18, 0, 0)


@dataclass
class DossierItem:
    id: str
    path: str
    reason: str


@dataclass
class Dossier:
    own: list[DossierItem] = field(default_factory=list)
    foreign_summaries: list[dict] = field(default_factory=list)
    foreign_paths: list[str] = field(default_factory=list)


def _date_key(rec: Record) -> tuple:
    try:
        d = parse_date(rec.as_of)
    except ValueError:
        return _UNPARSEABLE
    return (d.year, d.month, d.day)


def _sorted(recs) -> list[Record]:
    return sorted(recs, key=lambda r: (_date_key(r), r.id))


def _link_targets(rec: Record) -> set:
    return {l.get("to") for l in rec.links if isinstance(l, dict)}


def build_dossier(role: str, index: Index, cal: Calendar, today: WorldDate, limits: Limits, *,
                  seeds: list[str], regions: list[str], recently_changed: list[str],
                  listed: list[str], last_reads: list[str]) -> Dossier:
    own = {r.id: r for r in index.active.values()
           if r.owner == role and r.status == "active"}
    seed_recs = [index.active[s] for s in seeds
                 if s in index.active and index.active[s].status == "active"]
    reads = set(last_reads)

    def linked_seed(r: Record):
        for s in seed_recs:
            if s.id in _link_targets(r) or r.id in _link_targets(s):
                return s.id
        return None

    rules = [
        (lambda r: "seed" if r.id in seeds else
         ("read last call" if r.path in reads else None)),
        (lambda r: "ongoing" if r.ongoing else None),
        (lambda r: (f"linked to {s}" if (s := linked_seed(r)) else None)),
        (lambda r: f"region {r.region}" if r.region in regions else None),
        (lambda r: "changed recently" if r.id in recently_changed else None),
        (lambda r: "listed in a report" if r.id in listed else None),
    ]
    candidates: list[tuple[str, str]] = []
    seen: set = set()
    for rule in rules:
        for r in _sorted(own.values()):
            if r.id in seen:
                continue
            reason = rule(r)
            if reason:
                seen.add(r.id)
                candidates.append((r.id, reason))
    candidates = candidates[:limits.dossier_candidates]

    first = max(limits.dossier_own - limits.dossier_reserved_oldest, 0)
    chosen = candidates[:first]
    picked = {i for i, _ in chosen}

    def oldest_reason(r: Record) -> str:
        try:
            n = cal.days_between(parse_date(r.as_of), today)
        except ValueError:
            n = 0
        return f"oldest: last current {n} days ago"

    items = [DossierItem(i, own[i].path, why) for i, why in chosen]
    for r in _sorted(own.values()):
        if len(items) >= limits.dossier_own:
            break
        if r.id not in picked:
            picked.add(r.id)
            items.append(DossierItem(r.id, r.path, oldest_reason(r)))

    # Foreign context.
    def foreign(i):
        r = index.active.get(i)
        return r if r and r.status == "active" and r.owner != role else None

    f_ids: list[str] = []
    wanted = list(seeds) + list(listed)
    for it in items:
        wanted += [t for t in _link_ids(own[it.id])]
    for i in wanted:
        if i not in f_ids and foreign(i):
            f_ids.append(i)
    summaries = [{"id": r.id, "name": r.name, "type": r.type, "owner": r.owner,
                  "summary": r.summary, "as_of": r.as_of} for r in map(foreign, f_ids)]

    by_path = {r.path: r for r in index.active.values()}
    paths: list[str] = []
    for p in last_reads:
        r = by_path.get(p)
        if r and r.status == "active" and r.owner != role and p not in paths:
            paths.append(p)
    for i in seeds:
        r = foreign(i)
        if r and r.path not in paths:
            paths.append(r.path)
    return Dossier(items, summaries, paths[:limits.dossier_foreign_paths])


def _link_ids(rec: Record) -> list:
    return [l["to"] for l in rec.links if isinstance(l, dict) and l.get("to")]



def _in_question(question: str, rec: Record) -> bool:
    """True when the id, the name or an alias of the record occurs in the question as whole words."""
    for name in (rec.id, rec.name, *rec.aliases):
        name = str(name).strip()
        if name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", question, re.IGNORECASE):
            return True
    return False


def explore_dossier(role: str, index: Index, question: str, limits: Limits) -> Dossier:
    """What an Explore call is handed, picked from the question by name (design §8)."""
    active = [r for r in _sorted(index.active.values()) if r.status == "active"]
    own = {r.id: r for r in active if r.owner == role}
    named = [r.id for r in own.values() if _in_question(question, r)]
    chosen = list(named)
    for r in own.values():
        if r.id not in chosen and any(r.id in _link_targets(own[n]) or n in _link_targets(r)
                                      for n in named):
            chosen.append(r.id)
    items = [DossierItem(i, own[i].path, "named in the question" if i in named else "linked to a named one")
             for i in chosen[:limits.dossier_own]]
    foreign = [r for r in active if r.owner != role and _in_question(question, r)]
    summaries = [{"id": r.id, "name": r.name, "type": r.type, "owner": r.owner,
                  "summary": r.summary, "as_of": r.as_of} for r in foreign]
    return Dossier(items, summaries, [r.path for r in foreign][:limits.dossier_foreign_paths])
