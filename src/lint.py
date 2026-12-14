"""Lint for agent calls (spec 10.1 step 6): checks the files an agent changed."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .calendar import Period, parse_date
from .canon import CanonFile, check_caps, duplicate_ids, parse_canon
from .config import Limits
from .entity import Entity, EntityError, parse_entity, validate_entity
from .index import Index
from .observations import Observations, changed_rows, parse_observations, path_of, validate_observations
from .policy import PathError, can_write, classify, normalize_path
from .roles import DOMAIN_ROLES, FOLDER, owner_of
from .technology import TechEntry, parse_tech, validate_tech
from .textio import load_yaml, read_text

_READ_ERRORS = (EntityError, ValueError, yaml.YAMLError, UnicodeDecodeError, OSError)


@dataclass
class LintError:
    path: str
    rule: str
    message: str


@dataclass
class _Ctx:
    role: str
    mode: str
    before: Path
    after: Path
    changed: list[str]
    index: Index
    limits: Limits
    period: Period | None
    dossier_own: list[str]
    eligible: list[str] = field(default_factory=list)
    path_errors: list[LintError] = field(default_factory=list)
    kind: dict[str, str] = field(default_factory=dict)  # eligible path -> entity|canon|technology
    created: set[str] = field(default_factory=set)
    deleted: set[str] = field(default_factory=set)
    entities: dict[str, Entity] = field(default_factory=dict)       # parsed after-entities
    before_entities: dict[str, Entity] = field(default_factory=dict)
    parse_errors: list[LintError] = field(default_factory=list)
    tech_after: dict[str, list[TechEntry]] = field(default_factory=dict)
    tech_before: dict[str, list[TechEntry]] = field(default_factory=dict)
    canon_after: dict[str, CanonFile] = field(default_factory=dict)  # all canon files in after
    obs_after: dict[str, Observations] = field(default_factory=dict)   # changed observations files, parsed
    obs_before: dict[str, Observations] = field(default_factory=dict)

    def paths(self, kind: str):
        return [p for p in self.eligible if self.kind[p] == kind]


def _read(root: Path, path: str):
    f = root / path
    return read_text(f) if f.is_file() else None


def _kind_of(role: str, path: str) -> str | None:
    cls = classify(role, path)
    if cls == "own":
        return "entity"
    if cls in ("canon", "technology", "observations"):
        return cls
    return None


def _perr(ctx: _Ctx, path: str, what: str) -> None:
    ctx.parse_errors.append(LintError(path, "parse", f"{path}: {what}"))


def _build(ctx: _Ctx) -> _Ctx:
    seen: set[str] = set()
    for path in ctx.changed:
        if path in seen:
            continue
        seen.add(path)
        try:
            ok = normalize_path(path) == path and can_write(ctx.role, path)
        except PathError:
            ok = False
        kind = _kind_of(ctx.role, path) if ok else None
        if not ok or kind is None:
            ctx.path_errors.append(LintError(
                path, "path", f"{path}: role '{ctx.role}' may not change this path"))
            continue
        ctx.eligible.append(path)
        ctx.kind[path] = kind
    for path in ctx.eligible:
        b, a = (ctx.before / path).is_file(), (ctx.after / path).is_file()
        if a and not b:
            ctx.created.add(path)
        if b and not a:
            ctx.deleted.add(path)
    for path in ctx.eligible:
        kind = ctx.kind[path]
        if path in ctx.deleted and kind != "entity":
            _perr(ctx, path, "file deleted; canon and technology files must not vanish")
        if kind == "entity":
            _load_entity(ctx, path)
        elif kind == "technology":
            _load_tech(ctx, path)
        elif kind == "observations":
            _load_observations(ctx, path)
    _load_canon(ctx)
    return ctx


def _load_entity(ctx: _Ctx, path: str) -> None:
    if path not in ctx.deleted:
        try:
            ctx.entities[path] = parse_entity(read_text(ctx.after / path), path)
        except EntityError as err:
            _perr(ctx, path, f"cannot parse entity file: {err.message}")
        except _READ_ERRORS as err:
            _perr(ctx, path, f"cannot read entity file: {err}")
    if (ctx.before / path).is_file():
        try:
            ctx.before_entities[path] = parse_entity(read_text(ctx.before / path), path)
        except _READ_ERRORS:
            pass


def _load_tech(ctx: _Ctx, path: str) -> None:
    if path not in ctx.deleted:
        try:
            ctx.tech_after[path] = parse_tech(read_text(ctx.after / path))
        except _READ_ERRORS as err:
            _perr(ctx, path, f"cannot parse technology file: {err}")
    if (ctx.before / path).is_file():
        try:
            ctx.tech_before[path] = parse_tech(read_text(ctx.before / path))
        except _READ_ERRORS:
            pass


def _load_observations(ctx: _Ctx, path: str) -> None:
    if path not in ctx.deleted:
        try:
            ctx.obs_after[path] = parse_observations(read_text(ctx.after / path))
        except _READ_ERRORS as err:
            _perr(ctx, path, f"cannot read observations file: {err}")
    if (ctx.before / path).is_file():
        try:
            ctx.obs_before[path] = parse_observations(read_text(ctx.before / path))
        except _READ_ERRORS:
            pass


def _load_canon(ctx: _Ctx) -> None:
    changed = set(ctx.paths("canon"))
    folder = ctx.after / "canon"
    names = sorted(f.name for f in folder.glob("*.md")) if folder.is_dir() else []
    for name in names:
        path = f"canon/{name}"
        try:
            text = read_text(ctx.after / path)
        except _READ_ERRORS as err:
            if path in changed:
                _perr(ctx, path, f"cannot read canon file: {err}")
            continue
        cf = parse_canon(text, path == "canon/general.md")
        ctx.canon_after[path] = cf
        if path in changed:
            for raw in cf.errors:
                _perr(ctx, path, f"canon line is malformed: {raw.strip()!r}")


# --- rules -------------------------------------------------------------

def _rule_path(ctx: _Ctx) -> list[LintError]:
    return list(ctx.path_errors)


def _rule_deleted(ctx: _Ctx) -> list[LintError]:
    if ctx.role not in DOMAIN_ROLES:
        return []
    return [LintError(p, "deleted", f"{p}: entity files may not be deleted; end the entity instead")
            for p in ctx.paths("entity") if p in ctx.deleted]


def _rule_parse(ctx: _Ctx) -> list[LintError]:
    return list(ctx.parse_errors)


def _rule_entity(ctx: _Ctx) -> list[LintError]:
    return [LintError(p, "entity", m)
            for p, e in ctx.entities.items() for m in validate_entity(e, p, ctx.limits)]


def _keys(ids_names) -> set[str]:
    return {str(k).casefold() for k in ids_names if k is not None and k != ""}


def _rule_duplicate(ctx: _Ctx) -> list[LintError]:
    out = []
    others = list(ctx.index.active.values()) + list(ctx.index.tombstones.values())
    created = [p for p in ctx.created if p in ctx.entities]
    for p in created:
        e = ctx.entities[p]
        mine = _keys([e.id, e.name, *e.aliases])
        for o in others:
            clash = mine & _keys([o.id, o.name, *o.aliases])
            if clash:
                out.append(LintError(p, "duplicate",
                    f"{p}: new entity duplicates existing entity '{o.id}' ({o.path}) on {sorted(clash)}"))
        for q in created:
            if q <= p:
                continue
            f = ctx.entities[q]
            clash = mine & _keys([f.id, f.name, *f.aliases])
            if clash:
                msg = f"new entities {p} and {q} share {sorted(clash)}"
                out += [LintError(p, "duplicate", f"{p}: {msg}"), LintError(q, "duplicate", f"{q}: {msg}")]
    return out


def _rule_link(ctx: _Ctx) -> list[LintError]:
    valid = set(ctx.index.active) | {ctx.entities[p].id for p in ctx.created if p in ctx.entities}
    out = []
    for p, e in ctx.entities.items():
        for i, link in enumerate(e.links):
            if not isinstance(link, dict) or not link.get("to"):
                continue  # reported by the entity rule
            if not isinstance(link["to"], str):
                out.append(LintError(p, "link", f"{p}: link {i} has a 'to' that is not a text id"))
            elif link["to"] not in valid:
                out.append(LintError(p, "link",
                    f"{p}: link {i} points to '{link['to']}', which is not an active entity or created in this call"))
    return out


def _rule_as_of(ctx: _Ctx) -> list[LintError]:
    if ctx.mode != "tick" or ctx.period is None or ctx.role not in DOMAIN_ROLES:
        return []
    end = str(ctx.period.end)
    out = []
    for p in ctx.dossier_own:
        try:
            e = parse_entity(read_text(ctx.after / p), p)
        except FileNotFoundError:
            continue
        except _READ_ERRORS as err:
            out.append(LintError(p, "as_of", f"{p}: cannot read as_of: {err}"))
            continue
        if e.as_of != end:
            out.append(LintError(p, "as_of", f"{p}: as_of is {e.as_of!r}, expected the period end {end}"))
    return out


def _rule_date(ctx: _Ctx) -> list[LintError]:
    if ctx.period is None:
        return []
    end = ctx.period.end
    out = []
    for p, e in ctx.entities.items():
        items = [("as_of", e.as_of)]
        items += [(f"link {i} since", l.get("since")) for i, l in enumerate(e.links) if isinstance(l, dict)]
        items += [(f"ongoing {i} since", o.get("since")) for i, o in enumerate(e.ongoing) if isinstance(o, dict)]
        for label, value in items:
            try:
                d = parse_date(value)
            except ValueError:
                continue
            if d > end:
                out.append(LintError(p, "date", f"{p}: {label} {value} is later than the period end {end}"))
    return out


def _rule_tech(ctx: _Ctx) -> list[LintError]:
    out = []
    for p, entries in ctx.tech_after.items():
        out += [LintError(p, "tech", f"{p}: {m}") for m in validate_tech(entries, ctx.limits)]
        if p in ctx.tech_before:
            absorbed = {a for e in entries for a in e.absorbs}
            now = {e.id for e in entries}
            for e in ctx.tech_before[p]:
                if e.id not in now and e.id not in absorbed:
                    out.append(LintError(p, "tech",
                        f"{p}: technology '{e.id}' was removed without being absorbed by another entry"))
    return out


def _rule_canon_caps(ctx: _Ctx) -> list[LintError]:
    out = []
    changed = [p for p in ctx.paths("canon") if p in ctx.canon_after]
    for p in changed:
        out += [LintError(p, "canon_caps", f"{p}: {m}")
                for m in check_caps(ctx.canon_after[p], p == "canon/general.md", ctx.limits)]
    if changed:
        for dup in duplicate_ids(ctx.canon_after):
            involved = [p for p in changed if any(l.id == dup for l in ctx.canon_after[p].all_lines())]
            for p in involved or changed:
                out.append(LintError(p, "canon_caps", f"{p}: canon line id '{dup}' is used more than once across canon files"))
    return out


_OBS_HOW = ("Write the whole file with write_files: the first line `The following observations are true on {end}.`, "
            "then lines that start with `- `, with every figure of your domain worked out again for this period.")


def _rule_observations(ctx: _Ctx) -> list[LintError]:
    out = []
    for p, o in ctx.obs_after.items():
        out += [LintError(p, "observations", f"{p}: {m}") for m in validate_observations(o, ctx.limits)]
    if ctx.mode == "tick" and ctx.period is not None and ctx.role in DOMAIN_ROLES:
        own, end = path_of(ctx.role), str(ctx.period.end)
        if own not in ctx.obs_after and not (ctx.after / own).is_file():
            out.append(LintError(own, "observations",
                f"{own}: you did not write your observations file. Every tick call must rewrite it. "
                + _OBS_HOW.format(end=end)))
        else:
            out += _header_date(ctx, own, end)
    if ctx.mode == "explore":
        for p, o in ctx.obs_after.items():
            b = ctx.obs_before.get(p)
            if b is None:
                why = ("cannot read the earlier file to compare" if (ctx.before / p).is_file()
                       else "explore mode may not create an observations file")
                out.append(LintError(p, "observations", f"{p}: {why}"))
                continue
            if o.date != b.date:
                out.append(LintError(p, "observations", f"{p}: explore mode may not change the header"))
            rows = changed_rows(b, o)
            if rows > ctx.limits.explore_observation_rows:
                out.append(LintError(p, "observations",
                    f"{p}: explore mode may change at most {ctx.limits.explore_observation_rows} "
                    f"observation line, {rows} changed"))
    return out


def _header_date(ctx: _Ctx, path: str, end: str) -> list[LintError]:
    o = ctx.obs_after.get(path)
    changed = o is not None
    if o is None:
        try:
            o = parse_observations(read_text(ctx.after / path))
        except _READ_ERRORS as err:
            return [LintError(path, "observations", f"{path}: cannot read observations file: {err}")]
        errs = [LintError(path, "observations", f"{path}: {m}") for m in validate_observations(o, ctx.limits)]
    else:
        errs = []
    if o.date is not None and o.date != end:
        what = (f"the header date is {o.date}, but it must be the period end {end}" if changed
                else f"you did not update this file: it still reads {o.date}, from an earlier period, "
                     f"and the period you simulated ends on {end}. Every tick call must rewrite it")
        errs.append(LintError(path, "observations", f"{path}: {what}. " + _OBS_HOW.format(end=end)))
    return errs


def _rule_mode_limit(ctx: _Ctx) -> list[LintError]:
    cap = {"explore": ctx.limits.explore_files}.get(ctx.mode)
    if cap is None or len(ctx.changed) <= cap:
        return []
    return [LintError(p, "mode_limit",
                      f"{p}: {len(ctx.changed)} files changed, mode '{ctx.mode}' allows at most {cap}")
            for p in ctx.changed]


def _rule_explore(ctx: _Ctx) -> list[LintError]:
    if ctx.mode != "explore":
        return []
    out = []
    for p in ctx.paths("entity"):
        if p in ctx.created:
            out.append(LintError(p, "explore", f"{p}: explore mode may not create entities"))
            continue
        a, b = ctx.entities.get(p), ctx.before_entities.get(p)
        if a is None or b is None:
            continue
        for f in ("status", "links", "ongoing", "as_of"):
            if getattr(a, f) != getattr(b, f):
                out.append(LintError(p, "explore", f"{p}: explore mode may not change '{f}'"))
    for p in ctx.paths("technology"):
        out.append(LintError(p, "explore", f"{p}: explore mode may not change technology files"))
    return out


_RULES = (_rule_path, _rule_deleted, _rule_parse, _rule_entity, _rule_duplicate, _rule_link,
          _rule_as_of, _rule_date, _rule_tech, _rule_canon_caps, _rule_observations, _rule_mode_limit, _rule_explore)


def lint_call(role: str, mode: str, before: Path, after: Path, changed: list[str], index: Index,
              limits: Limits, *, period: Period | None, dossier_own: list[str]) -> list[LintError]:
    ctx = _build(_Ctx(role, mode, Path(before), Path(after), list(changed), index, limits,
                      period, list(dossier_own)))
    errors: list[LintError] = []
    for rule in _RULES:
        errors += rule(ctx)
    return errors


def passing_files(changed: list[str], errors: list[LintError]) -> list[str]:
    bad = {e.path for e in errors}
    return [p for p in changed if p not in bad]


# --- the whole world (Genesis) ------------------------------------------

_TOP_FILES = frozenset({"world.yaml", "world_notes.md", "state.yaml", "inbox.yaml", "index.yaml"})
_FLAT_DIRS = {"chronicle": ".md", "ticks": ".md", "reports": ".md"}


def _world_kind(path: str) -> str | None:
    """`entity`, `canon`, `technology`, `observations` or `other` for a path of the section 6 layout, else None."""
    parts = path.split("/")
    if path in _TOP_FILES:
        return "other"
    if len(parts) == 2 and parts[0] == "genesis":
        return "other"
    if len(parts) == 2 and parts[0] in _FLAT_DIRS and parts[1].endswith(_FLAT_DIRS[parts[0]]):
        return "other"
    if _kind_of("continuity", path) in ("canon", "technology", "observations"):
        return _kind_of("continuity", path)
    if owner_of(path) is not None or (len(parts) == 3 and parts[0] == "_archive"
                                      and owner_of("/".join(parts[1:])) is not None):
        return "entity"
    return None


def _state_period(world: Path) -> Period | None:
    try:
        d = parse_date(str((load_yaml(read_text(world / "state.yaml")) or {}).get("date")))
    except (ValueError, AttributeError, *_READ_ERRORS):
        return None
    return Period(d, d)


def _rule_world_observations(ctx: _Ctx) -> list[LintError]:
    out = []
    for p, o in ctx.obs_after.items():
        out += [LintError(p, "observations", f"{p}: {m}") for m in validate_observations(o, ctx.limits)]
        if ctx.period is not None and o.date is not None and o.date != str(ctx.period.end):
            out.append(LintError(p, "observations",
                f"{p}: the header date is {o.date}, expected the date of state.yaml {ctx.period.end}"))
    return out


def lint_world(world: Path, limits: Limits) -> list[LintError]:
    """Every file of a world folder: layout, parse, entity, duplicate, link, date, tech and canon caps."""
    world = Path(world)
    ctx = _Ctx("continuity", "genesis", world, world, [], Index(), limits, _state_period(world), [])
    # The world is the repository root, so its git folder is not part of the world.
    for f in sorted(p for p in world.rglob("*") if p.is_file() and p.relative_to(world).parts[0] != ".git"):
        path = f.relative_to(world).as_posix()
        try:
            ok = normalize_path(path) == path
        except PathError:
            ok = False
        kind = _world_kind(path) if ok else None
        if kind is None:
            ctx.path_errors.append(LintError(path, "path", f"{path}: not a file of the world layout"))
            continue
        ctx.changed.append(path)
        if kind == "other":
            if path.endswith(".yaml"):
                try:
                    load_yaml(read_text(f))
                except _READ_ERRORS as err:
                    _perr(ctx, path, f"cannot parse yaml: {err}")
            continue
        ctx.eligible.append(path)
        ctx.kind[path] = kind
        if kind == "entity":
            ctx.created.add(path)
            _load_entity(ctx, path)
        elif kind == "technology":
            _load_tech(ctx, path)
        elif kind == "observations":
            _load_observations(ctx, path)
    _load_canon(ctx)
    errors: list[LintError] = []
    for rule in (_rule_path, _rule_parse, _rule_entity, _rule_duplicate, _rule_link, _rule_date,
                 _rule_tech, _rule_canon_caps, _rule_world_observations):
        errors += rule(ctx)
    return errors


def unresolved_ids(world: Path) -> list[LintError]:
    """One `ids` error for every technology `known_by` id and every canon `about` id that has no entity file."""
    world = Path(world)
    have = {f.stem for folder in set(FOLDER.values()) for base in (world, world / "_archive")
            if (base / folder).is_dir() for f in (base / folder).glob("*.md")}
    out: list[LintError] = []
    tech = world / "technology"
    for f in sorted(tech.glob("*.yaml")) if tech.is_dir() else []:
        path = f"technology/{f.name}"
        try:
            entries = parse_tech(read_text(f))
        except _READ_ERRORS:
            continue    # the parse rule of the world lint reports it
        for e in entries:
            out += [LintError(path, "ids", f"{path}: technology '{e.id}' is known_by '{i}', which has no entity file")
                    for i in dict.fromkeys(str(x) for x in e.known_by) if i not in have]
    canon = world / "canon"
    for f in sorted(canon.glob("*.md")) if canon.is_dir() else []:
        path = f"canon/{f.name}"
        try:
            cf = parse_canon(read_text(f), path == "canon/general.md")
        except _READ_ERRORS:
            continue
        for line in cf.all_lines():
            out += [LintError(path, "ids", f"{path}: canon line '{line.id}' is about '{i}', which has no entity file")
                    for i in dict.fromkeys(line.about) if i not in have]
    return out
