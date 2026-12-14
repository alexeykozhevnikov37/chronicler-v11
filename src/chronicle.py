"""The chronicle (§5.5): one narrative per step, `chronicle/P-NNNN-<date>.md`."""
from __future__ import annotations

import re
from pathlib import Path

from .textio import dump_yaml, read_text, write_text

DIR = "chronicle"

_NAME_RE = re.compile(r"P-([0-9]{4,})-.+\.md")


def path_of(prompt: int, date: str) -> str:
    return f"{DIR}/P-{prompt:04d}-{date}.md"


def write_entry(world: Path, prompt: int, period_from: str, period_to: str, headline: str, narrative: str) -> str:
    """Write the entry of a prompt, named by the last day of its period, and return its path."""
    path = path_of(prompt, period_to)
    front = dump_yaml({"prompt": f"P-{prompt:04d}", "period": {"from": period_from, "to": period_to},
                       "headline": headline})
    body = narrative.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")
    write_text(Path(world) / path, f"---\n{front}---\n{body}\n")
    return path


def _entries(world: Path) -> list[tuple[int, Path]]:
    """(prompt, file) of every entry, the oldest first."""
    return sorted((int(m.group(1)), p) for p in (Path(world) / DIR).glob("*.md")
                  if (m := _NAME_RE.fullmatch(p.name)))


def narrative_of(world: Path, prompt: int) -> str | None:
    """The body of the entry of a prompt, without the frontmatter."""
    return next((read_text(p).split("\n---\n", 1)[1] for n, p in _entries(world) if n == prompt), None)


def last_texts(world: Path, n: int) -> list[str]:
    """The last `n` entries as whole files, the oldest first."""
    entries = _entries(world)
    return [read_text(p) for _, p in entries[max(0, len(entries) - n):]]
