"""state.yaml: current date, open threads, last tick digest, narration, texture pool, schedule and counters (§7.5)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from chronicler.calendar import Period, parse_date
from chronicler.config import Limits
from chronicler.textio import dump_yaml, load_yaml, read_text, write_text


def _default_counters() -> dict[str, int]:
    return {"tick": 1, "decree": 1, "inquiry": 1}


@dataclass
class State:
    date: str = ""
    open_threads: str = ""
    last_tick_digest: str = ""
    narration: str = ""
    texture_pool: list[dict] = field(default_factory=list)
    schedule: list[dict] = field(default_factory=list)
    paused: dict | None = None
    counters: dict[str, int] = field(default_factory=_default_counters)
    last_span: dict | None = None   # {"years", "months", "days"} of the last step
    ongoing_shown: list[dict] = field(default_factory=list)   # each {"entity", "what"}

    def take(self, counter: str) -> int:
        """Return the current value of a counter and increment it (unknown counters start at 1)."""
        value = int(self.counters.get(counter, 1))
        self.counters[counter] = value + 1
        return value

    def add_schedule(self, entries: list[dict], by: str) -> None:
        for e in entries:
            self.schedule.append({**e, "by": by})

    def pop_due(self, period: Period) -> list[dict]:
        due = [e for e in self.schedule if period.contains(parse_date(e["date"]))]
        self.schedule = [e for e in self.schedule if not period.contains(parse_date(e["date"]))]
        return sorted(due, key=lambda e: parse_date(e["date"]))

    def age_texture(self, tick: int, limits: Limits) -> None:
        kept = [t for t in self.texture_pool if tick - t["added_tick"] <= limits.texture_ticks]
        kept.sort(key=lambda t: t["added_tick"])
        self.texture_pool = kept[-limits.texture_pool:] if limits.texture_pool > 0 else []

    def use_texture(self, ids: list[str]) -> None:
        used = set(ids)
        self.texture_pool = [t for t in self.texture_pool if t["id"] not in used]


def load_state(world: Path) -> State:
    data = load_yaml(read_text(Path(world) / "state.yaml")) or {}
    s = State()
    for key in ("date", "open_threads", "last_tick_digest", "narration"):
        if data.get(key) is not None:
            setattr(s, key, str(data[key]))
    s.texture_pool = list(data.get("texture_pool") or [])
    s.schedule = list(data.get("schedule") or [])
    s.paused = data.get("paused")
    s.counters = {**_default_counters(), **{k: int(v) for k, v in (data.get("counters") or {}).items()}}
    s.last_span = dict(data["last_span"]) if data.get("last_span") else None
    s.ongoing_shown = list(data.get("ongoing_shown") or [])
    return s


def save_state(world: Path, s: State) -> None:
    write_text(Path(world) / "state.yaml", dump_yaml({
        "date": s.date, "open_threads": s.open_threads, "last_tick_digest": s.last_tick_digest,
        "narration": s.narration, "texture_pool": s.texture_pool, "schedule": s.schedule,
        "paused": s.paused, "counters": s.counters, "last_span": s.last_span,
        "ongoing_shown": s.ongoing_shown,
    }))
