"""What a call with tools is given (§6): the second system block and the input message."""
from __future__ import annotations

from pathlib import Path

from . import chronicle, current, knowledge
from .config import Limits
from .textio import dump_yaml, load_yaml, read_text

WORLD = "world.yaml"
NOTES = "world_notes.md"


def _sections(sections: list[tuple[str, str]]) -> str:
    """Each section under its title; one that has nothing is left out."""
    return "".join(f"=== {title} ===\n{body}\n" for title, text in sections if (body := text.rstrip("\n")))


def _read(world: Path, path: str) -> str:
    file = Path(world) / path
    return read_text(file) if file.exists() else ""


def _yaml(mapping: dict | None) -> str:
    filled = {k: v for k, v in (mapping or {}).items() if v}
    return dump_yaml(filled) if filled else ""


def world_facts(world: Path) -> dict:
    """`world.yaml` as a call may be given it: the world's name is only a label (§8.8), and no call gets it."""
    facts = load_yaml(_read(world, WORLD)) or {}
    facts.pop("name", None)
    return facts


def world_block(world: Path) -> str:
    """`world.yaml` and every knowledge file, the second system block."""
    facts = world_facts(world)
    return _sections([(WORLD, dump_yaml(facts) if facts else ""),
                      *((p, _read(world, p)) for p in knowledge.paths(world))])


def call_input(kind: str, world: Path, limits: Limits, *, date: str, period: dict | None = None, register: int,
               user_text: str = "", rows: list[dict] | None = None, labels: list[tuple[str, int]] | None = None,
               settled: dict | None = None, genesis: dict | None = None) -> str:
    """The input message. Without `rows` (Genesis) there are neither history rows nor labels."""
    call = {"kind": kind, "date": date, "period": period, "register": register}
    sections = [
        ("call", dump_yaml({k: v for k, v in call.items() if v is not None})),
        (NOTES, _read(world, NOTES)),
        (current.PATH, _read(world, current.PATH)),
        ("chronicle", "\n".join(chronicle.last_texts(world, limits.chronicle_given))),
        ("user text", user_text),
    ]
    if rows is not None:
        sections += [
            ("history rows", dump_yaml(rows) if rows else "(none)"),
            ("labels in use", "\n".join(f"{label} ({count})" for label, count in labels or []) or "(none)"),
        ]
    sections += [("settled", _yaml(settled)), ("genesis", _yaml(genesis))]
    return _sections(sections)
