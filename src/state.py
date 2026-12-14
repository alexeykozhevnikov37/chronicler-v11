"""state.yaml: the current date and the span of the last step (§5.8)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from .textio import dump_yaml, load_yaml, read_text, write_text


@dataclass
class State:
    date: str
    last_span: dict | None = None   # {"years", "months", "days"}


def load_state(world: Path) -> State:
    return State(**load_yaml(read_text(Path(world) / "state.yaml")))


def save_state(world: Path, s: State) -> None:
    write_text(Path(world) / "state.yaml", dump_yaml(asdict(s)))
