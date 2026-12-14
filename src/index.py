"""Entity index, tombstones, archive sweep and revival (spec §7.1, §7.2)."""
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .entity import EntityError, dump_entity, load_entity
from .roles import DOMAIN_ROLES, FOLDER, owner_of
from .textio import dump_yaml, load_yaml, read_text, write_text

ARCHIVE = "_archive"


@dataclass
class Record:
    id: str
    name: str
    aliases: list
    type: str
    owner: str
    status: str
    region: str
    summary: str
    links: list
    ongoing: list
    as_of: str
    path: str


@dataclass
class Tombstone:
    id: str
    name: str
    aliases: list
    type: str
    owner: str
    region: str
    fate: str | None
    epitaph: str
    ended: str
    path: str


@dataclass
class Index:
    active: dict = field(default_factory=dict)
    tombstones: dict = field(default_factory=dict)
    errors: list = field(default_factory=list)

    def find(self, name: str) -> list:
        key = str(name).casefold()

        def hit(x) -> bool:
            names = [x.id, x.name, *x.aliases]
            return any(str(n).casefold() == key for n in names)

        return ([r for r in self.active.values() if hit(r)]
                + [t for t in self.tombstones.values() if hit(t)])

    def owned_by(self, role: str) -> list:
        return [r for r in self.active.values() if r.owner == role]


def _files(world: Path, prefix: str):
    for role in DOMAIN_ROLES:
        folder = FOLDER[role]
        rel = f"{prefix}{folder}"
        d = Path(world) / rel
        if d.is_dir():
            for f in sorted(d.glob("*.md")):
                if f.is_file():
                    yield role, f, f"{rel}/{f.name}"


def build_index(world: Path) -> Index:
    ix = Index()
    for role, f, rel in _files(world, ""):
        try:
            e = load_entity(f, rel)
        except (EntityError, UnicodeDecodeError) as err:
            ix.errors.append(str(err) if isinstance(err, EntityError) else f"{rel}: {err}")
            continue
        if e.id in ix.active:
            ix.errors.append(f"duplicate id {e.id!r}: {rel} ignored, {ix.active[e.id].path} kept")
            continue
        ix.active[e.id] = Record(e.id, e.name, list(e.aliases), e.type, role, e.status,
                                 e.region, e.summary, list(e.links), list(e.ongoing),
                                 e.as_of, rel)
    for role, f, rel in _files(world, ARCHIVE + "/"):
        try:
            e = load_entity(f, rel)
        except (EntityError, UnicodeDecodeError) as err:
            ix.errors.append(str(err) if isinstance(err, EntityError) else f"{rel}: {err}")
            continue
        if e.id in ix.active or e.id in ix.tombstones:
            first = ix.active[e.id].path if e.id in ix.active else ix.tombstones[e.id].path
            ix.errors.append(f"duplicate id {e.id!r}: {rel} ignored, {first} kept")
            continue
        ix.tombstones[e.id] = Tombstone(e.id, e.name, list(e.aliases), e.type, role,
                                        e.region, e.fate, e.summary, e.as_of, rel)
    return ix


def write_index(world: Path, index: Index) -> None:
    data = {
        "active": [asdict(r) for r in index.active.values()],
        "tombstones": [asdict(t) for t in index.tombstones.values()],
        "errors": list(index.errors),
    }
    write_text(Path(world) / "index.yaml", dump_yaml(data))


def read_index(world: Path) -> Index:
    data = load_yaml(read_text(Path(world) / "index.yaml")) or {}
    return Index(
        active={d["id"]: Record(**d) for d in data.get("active") or []},
        tombstones={d["id"]: Tombstone(**d) for d in data.get("tombstones") or []},
        errors=list(data.get("errors") or []),
    )


def archive_sweep(world: Path, index: Index):
    world = Path(world)
    moved: list[str] = []
    unlinks: list[tuple[str, str, str]] = []
    linkers = [r for r in index.active.values() if r.status == "active"]
    for rec in sorted((r for r in index.active.values() if r.status == "ended"),
                      key=lambda r: r.id):
        blockers = sorted(
            r.id for r in linkers
            if any(isinstance(l, dict) and l.get("to") == rec.id for l in r.links))
        if blockers:
            for b in blockers:
                unlinks.append((owner_of(index.active[b].path), b, rec.id))
            continue
        dest = world / ARCHIVE / rec.path
        if dest.exists():
            raise FileExistsError(f"cannot archive {rec.path}: {dest} already exists")
        dest.parent.mkdir(parents=True, exist_ok=True)
        (world / rec.path).rename(dest)
        moved.append(rec.id)
    return moved, unlinks


def restore(world: Path, index: Index, entity_id: str) -> str:
    world = Path(world)
    tomb = index.tombstones.get(entity_id)
    if tomb is None:
        raise KeyError(entity_id)
    src = world / tomb.path
    if (world / tomb.path[len(ARCHIVE) + 1:]).exists():
        raise FileExistsError(f"cannot restore {entity_id}: {tomb.path[len(ARCHIVE) + 1:]} already exists")
    e = load_entity(src, tomb.path)
    e.status = "active"
    e.fate = None
    rel = tomb.path[len(ARCHIVE) + 1:]
    write_text(world / rel, dump_entity(e))
    src.unlink()
    return rel
