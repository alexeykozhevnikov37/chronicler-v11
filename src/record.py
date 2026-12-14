"""Pass records `ticks/NNNN.md` (§7.7); their frontmatter is the app's tick memory."""
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

import yaml

from .calendar import Period
from .runner import Usage
from .textio import dump_yaml, load_yaml, read_text, write_text
from .tools import FailedRead, ReadEntry


@dataclass
class CallRecord:
    name: str
    role: str
    mode: str
    brief: dict
    minimal: list[str]
    reads: list[ReadEntry]
    written: list[str]
    report: dict | None
    merged: list[str]
    usage: Usage
    turns: int
    notes: list[str] = field(default_factory=list)
    base: str = ""
    commit: str | None = None
    started: str = ""
    seconds: float = 0.0
    model_seconds: float = 0.0
    failed_reads: list[FailedRead] = field(default_factory=list)
    tools: dict[str, int] = field(default_factory=dict)


@dataclass
class PassRecord:
    tick: int
    period: Period
    open_threads: str
    digest: str
    calls: list[CallRecord]
    changed: list[str] = field(default_factory=list)
    ended: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    name: str | None = None
    verdict: dict | None = None
    revivals: list[str] = field(default_factory=list)
    paused: bool = False
    moves: dict = field(default_factory=lambda: {"archived": [], "revived": [], "restored": []})
    chronicler: list[dict] = field(default_factory=list)


def debug_entry(rec: CallRecord) -> dict:
    dossier = (rec.brief or {}).get("dossier") or {}
    return {"kind": "agent", "name": rec.name, "role": rec.role, "mode": rec.mode,
            "started": rec.started, "seconds": rec.seconds, "model_seconds": rec.model_seconds,
            "usage": {"input": rec.usage.total_input, "output": rec.usage.output},
            "minimal": list(rec.minimal),
            "dossier": [{"path": d.get("path", ""), "reason": d.get("reason", "")} for d in dossier.get("own") or []],
            "foreign": list((dossier.get("foreign") or {}).get("paths") or []),
            "failed_reads": [{"path": f.path, "reason": f.reason} for f in rec.failed_reads],
            "reads": [{"path": r.path, "class": r.cls} for r in rec.reads],
            "written": list(rec.written), "merged": list(rec.merged), "notes": list(rec.notes),
            "tools": dict(rec.tools)}


def record_path(tick: int) -> str:
    return f"ticks/{tick:04d}.md"


def _bullets(items) -> str:
    return "".join(f"- {i}\n" for i in items) if items else "(none)\n"


def _fence(obj) -> str:
    return "```yaml\n" + dump_yaml(obj) + "```\n"


def _reads_by_role(rec: PassRecord) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for c in rec.calls:
        seen = out.setdefault(c.role, [])
        for r in c.reads:
            if r.path not in seen:
                seen.append(r.path)
    return out


def _union(old, new) -> list:
    return list(dict.fromkeys([*(old or []), *new]))


def _front(rec: PassRecord) -> dict:
    return {
        "tick": rec.tick,
        "period": {"start": str(rec.period.start), "end": str(rec.period.end)},
        "calls": len(rec.calls),
        "reads": _reads_by_role(rec),
        "changed": list(rec.changed),
        "ended": list(rec.ended),
        "revivals": list(rec.revivals),
        "paused": bool(rec.paused),
    }


def _title(rec: PassRecord) -> str:
    if rec.name:
        return f"# Pass {PurePosixPath(rec.name).stem}\n\n"
    return f"# Tick {rec.tick}\n\n"


def _body(rec: PassRecord) -> str:
    out = ["## Header\n\n"]
    out.append(f"- Period: {rec.period.start} to {rec.period.end}\n")
    out.append(f"- Open threads: {rec.open_threads}\n")
    out.append(f"- Digest: {rec.digest}\n")
    out.append(f"- Calls: {len(rec.calls)}\n\n")
    for c in rec.calls:
        out.append(f"## {c.name}\n\n### Brief\n\n{_fence(c.brief)}\n")
        out.append(f"### Minimal set\n\n{_bullets(c.minimal)}\n")
        out.append("### Read log\n\n| path | class |\n| --- | --- |\n")
        out.extend(f"| {r.path} | {r.cls} |\n" for r in c.reads)
        out.append(f"\n### Written\n\n{_bullets(c.written)}\n")
        out.append(f"### Merged\n\n{_bullets(c.merged)}\n")
        out.append("### Report\n\n" + (_fence(c.report) if c.report is not None else "(none)\n") + "\n")
        u = c.usage
        out.append(f"### Usage\n\ninput {u.input}, output {u.output}, cache read {u.cache_read}, "
                   f"cache write {u.cache_write}, turns {c.turns}\n"
                   f"started {c.started}, {c.seconds:.1f} s, model {c.model_seconds:.1f} s\n\n")
        if c.notes:
            out.append(f"### Notes\n\n{_bullets(c.notes)}\n")
    out.append("## Reads\n\n| agent | minimal set size | extra reads |\n| --- | --- | --- |\n")
    for c in rec.calls:
        extra = [r for r in c.reads if r.path not in set(c.minimal)]
        out.append(f"| {c.name} | {len(c.minimal)} | {len(extra)} |\n")
    out.append("\n## App moves\n\n")
    for key in ("archived", "revived", "restored"):
        out.append(f"- {key}: {', '.join(rec.moves.get(key) or []) or '(none)'}\n")
    out.append("\n## Chronicler calls\n\n")
    if rec.chronicler:
        out.append("| call | started | seconds | input | output |\n| --- | --- | --- | --- | --- |\n")
        for c in rec.chronicler:
            u = c.get("usage") or {}
            out.append(f"| {c['call']} | {c['started']} | {float(c['seconds']):.1f} | "
                       f"{u.get('input', 0)} | {u.get('output', 0)} |\n")
    else:
        out.append("(none)\n")
    out.append(f"\n## Chronicler notes\n\n{_bullets(rec.notes)}\n")
    out.append("## Verdict\n\n" + (_fence(rec.verdict) if rec.verdict is not None else "(none)\n"))
    return "".join(out)


def _document(front: dict, title: str, body: str) -> str:
    return "---\n" + dump_yaml(front) + "---\n" + title + body


def render_record(rec: PassRecord) -> str:
    return _document(_front(rec), _title(rec), _body(rec))


def _split(text: str) -> tuple[dict, str] | None:
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 3)
    if end < 0:
        return None
    try:
        fm = load_yaml(text[4:end + 1])
    except yaml.YAMLError:
        return None
    return (fm, text[end + 5:]) if isinstance(fm, dict) else None


def write_record(world: Path, rec: PassRecord, resume: bool = False) -> str:
    path = rec.name or record_path(rec.tick)
    target = Path(world) / path
    old = None
    if resume and target.exists():
        try:
            old = _split(read_text(target))
        except (OSError, UnicodeDecodeError):
            old = None
    if old is None:
        write_text(target, render_record(rec))
        return path
    old_front, old_body = old
    front = _front(rec)
    reads: dict[str, list[str]] = {k: list(v) for k, v in (old_front.get("reads") or {}).items()}
    for role, paths in front["reads"].items():
        reads[role] = _union(reads.get(role), paths)
    front["reads"] = reads
    front["calls"] = int(old_front.get("calls") or 0) + len(rec.calls)
    for key in ("changed", "ended", "revivals"):
        front[key] = _union(old_front.get(key), front[key])
    write_text(target, _document(front, "", old_body + f"\n# Tick {rec.tick}, resumed\n\n" + _body(rec)))
    return path


def _frontmatter(path: Path) -> dict | None:
    try:
        text = read_text(path)
    except (OSError, UnicodeDecodeError):
        return None
    if not text.startswith("---\n"):
        return None
    end = text.find("\n---\n", 3)
    if end < 0:
        return None
    try:
        fm = load_yaml(text[4:end + 1])
    except yaml.YAMLError:
        return None
    return fm if isinstance(fm, dict) else None


def read_recent(world: Path, tick: int, n: int) -> list[dict]:
    out = []
    for t in range(tick - 1, tick - n - 1, -1):
        if t < 0:
            break
        fm = _frontmatter(Path(world) / record_path(t))
        if fm is not None:
            out.append(fm)
    return out


def last_reads(recent: list[dict], role: str) -> list[str]:
    for fm in recent:
        reads = fm.get("reads")
        if isinstance(reads, dict) and role in reads:
            return list(reads[role])
    return []


def ids_in(recent: list[dict], key: str, n: int) -> set[str]:
    out: set[str] = set()
    for fm in recent[:n]:
        v = fm.get(key)
        if isinstance(v, list):
            out.update(v)
    return out
