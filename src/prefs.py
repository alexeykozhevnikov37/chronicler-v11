"""The user's preferences that live outside any world and outside the configuration file (§13.1)."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from src.textio import write_text

if TYPE_CHECKING:
    from src.config import Limits    # config imports this module

UNITS = ("SI", "US")
PREFS_ENV = "CHRONICLER_PREFS"


def prefs_path() -> Path:
    env = os.environ.get(PREFS_ENV)
    return Path(env) if env else Path.home() / ".chronicler" / "preferences.json"


def _load(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(path: Path, **changes) -> None:
    """Write the file with `changes` merged into what it holds, so one preference never erases another."""
    write_text(Path(path), json.dumps({**_load(path), **changes}) + "\n")


def load_units(path: Path) -> str:
    """The saved measuring system; "SI" when the file is missing, unreadable or names an unknown one."""
    units = _load(path).get("units")
    return units if units in UNITS else "SI"


def save_units(path: Path, units: str) -> None:
    if units not in UNITS:
        raise ValueError(f"unknown units {units!r}; expected one of {', '.join(UNITS)}")
    _save(path, units=units)


def load_register(path: Path, limits: Limits) -> int:
    """The saved register; the default when the file is missing or unreadable, or the value is not one of the
    slider's steps (§9)."""
    value = _load(path).get("register")
    if (type(value) is int and limits.register_min <= value <= limits.register_max
            and (value - limits.register_min) % limits.register_step == 0):
        return value
    return limits.register_default


def save_register(path: Path, value: int) -> None:
    _save(path, register=value)
