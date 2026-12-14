"""The user's preferences that live outside any world and outside the configuration file (v10 §17.1)."""
import json
import os
from pathlib import Path

from chronicler.textio import write_text

UNITS = ("SI", "US")
TONES = ("all-round", "epic", "realistic", "intrigue", "other")
DEFAULT_TONE = "all-round"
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


def clean_tone_note(note: str, limit: int) -> str:
    """The one-line note of the `other` tone: whitespace collapsed, at most `limit` characters."""
    return " ".join(str(note).split())[:limit].rstrip()


def load_tone(path: Path, limit: int) -> tuple[str, str]:
    """The saved tone and its note; ("all-round", "") when the file is missing, unreadable or names an unknown tone.
    The note is kept only for `other`."""
    data = _load(path)
    tone = data.get("tone")
    if tone not in TONES:
        return DEFAULT_TONE, ""
    note = data.get("tone_note")
    return tone, clean_tone_note(note, limit) if tone == "other" and isinstance(note, str) else ""


def save_tone(path: Path, tone: str, note: str = "") -> None:
    if tone not in TONES:
        raise ValueError(f"unknown tone {tone!r}; expected one of {', '.join(TONES)}")
    _save(path, tone=tone, tone_note=note if tone == "other" else "")
