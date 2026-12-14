"""Application configuration. All numeric caps live in Limits."""
import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from src.prefs import load_register, load_units, prefs_path
from src.prompts import CALL_KINDS

# How long the prompt cache keeps the system prompt and the input of a call (§11).
PROMPT_CACHE_TTL = "1h"


@dataclass(frozen=True)
class Limits:
    """The limits of §11; the last group is the UI's."""
    span_min_days: int = 1
    span_max_years: int = 1_000_000
    kb_files: int = 40
    kb_file_chars: int = 20_000
    kb_total_chars: int = 200_000
    kb_description_chars: int = 200
    boundaries_max: int = 15
    current_chars: int = 40_000
    ongoing_max: int = 20
    ongoing_chars: int = 200
    ongoing_shown: int = 7
    history_summary_chars: int = 150
    history_description_chars: int = 1000
    history_about_max: int = 8
    label_chars: int = 40
    history_prefetch: int = 40
    history_recent_prompts: int = 3
    labels_shown: int = 300
    history_find_max: int = 50
    history_read_batch: int = 20
    history_add_batch: int = 50
    genesis_history: int = 300
    tool_batch_files: int = 40
    max_turns: int = 50
    cut_off_retries: int = 2
    answer_corrections: int = 2
    lint_revisions: int = 3
    call_retries: int = 1
    api_attempts: int = 10
    api_wait_s: float = 300.0
    stop_poll_s: float = 0.5
    headline_chars: int = 140
    narrative_words: int = 1500
    reply_words: int = 800
    inquiries_per_step: int = 2
    brief_sentences: int = 3
    choice_options: int = 3
    option_chars: int = 200
    explore_questions: int = 1
    genesis_questions: int = 3
    imagined_items: int = 40
    notes_max: int = 30
    note_chars: int = 200
    chronicle_given: int = 2
    register_min: int = 0
    register_max: int = 100
    register_step: int = 10
    register_default: int = 50
    max_tokens: int = 16_000
    world_max_tokens: int = 32_000

    window_width: int = 1200
    window_height: int = 800
    load_rows: int = 5
    map_preview_px: int = 240
    button_width: int = 140
    hourglass_ms: int = 500
    span_edit_max: int = 99_999_999
    log_bytes: int = 5_000_000
    log_backups: int = 3
    close_wait_s: float = 30.0


# The model of each call kind (§12).
DEFAULT_MODELS: dict[str, str] = {
    "step": "claude-sonnet-5-5",
    "explore": "claude-sonnet-5-5",
    "genesis-sheet": "claude-sonnet-5-5",
    "genesis-world": "claude-sonnet-5-5",
    "intake": "claude-haiku-5-5",
    "span": "claude-haiku-5-5",
}

# Every call thinks at low effort unless the config file says otherwise.
DEFAULT_EFFORT: dict[str, str] = {k: "low" for k in CALL_KINDS}

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
LOGS_DIR = Path(__file__).resolve().parent.parent / "logs"


@dataclass(frozen=True)
class AppConfig:
    repo: Path
    world: str
    branch: str = "master"
    remote: str = "origin"
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MODELS))
    effort: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_EFFORT))
    prompts_dir: Path = PROMPTS_DIR
    limits: Limits = field(default_factory=Limits)
    units: str = "SI"
    register: int = Limits.register_default


@dataclass(frozen=True)
class Settings:
    worlds_home: Path
    branch: str = "master"
    remote: str = "origin"
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MODELS))
    effort: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_EFFORT))
    prompts_dir: Path = PROMPTS_DIR
    logs_dir: Path = LOGS_DIR
    limits: Limits = field(default_factory=Limits)
    units: str = "SI"
    register: int = Limits.register_default


def default_config_path() -> Path:
    """`chronicler.toml` in the application folder, the parent of the package."""
    return Path(__file__).resolve().parent.parent / "chronicler.toml"


def load_settings(path: Path | None = None) -> Settings:
    if path is None:
        env = os.environ.get("CHRONICLER_CONFIG")
        path = Path(env) if env else default_config_path()
    path = Path(path)
    data = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    app = data.get("app", {})
    lim = data.get("limits", {})
    known = {f.name for f in fields(Limits)}
    for key in lim:
        if key not in known:
            raise ValueError(f"unknown limit: {key}")
    models = dict(data.get("models", {}))
    effort = dict(data.get("effort", {}))
    for table in (models, effort):
        for key in table:
            if key not in CALL_KINDS:
                raise ValueError(f"unknown call kind: {key}")
    kwargs = {"worlds_home": Path(app["worlds_home"]) if "worlds_home" in app
              else Path.home() / "Chronicler" / "worlds"}
    for k in ("branch", "remote"):
        if k in app:
            kwargs[k] = app[k]
    if "prompts_dir" in app:
        kwargs["prompts_dir"] = Path(app["prompts_dir"])
    logs_dir = os.environ.get("CHRONICLER_LOG_DIR") or app.get("logs_dir")
    if logs_dir:
        kwargs["logs_dir"] = Path(logs_dir)
    limits = Limits(**lim)
    return Settings(models={**DEFAULT_MODELS, **models}, effort={**DEFAULT_EFFORT, **effort}, limits=limits,
                    units=load_units(prefs_path()), register=load_register(prefs_path(), limits), **kwargs)


def world_config(s: Settings, world_id: str) -> AppConfig:
    return AppConfig(repo=s.worlds_home / world_id, world=world_id, branch=s.branch, remote=s.remote,
                     models=dict(s.models), effort=dict(s.effort), prompts_dir=s.prompts_dir, limits=s.limits,
                     units=s.units, register=s.register)
