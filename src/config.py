"""Application configuration. All numeric caps live in Limits."""
import os
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path

from chronicler.prefs import load_tone, load_units, prefs_path
from chronicler.prompts import CHRONICLER_KINDS
from chronicler.roles import DOMAIN_ROLES, ROLES

# How long the prompt cache keeps the system prompt and the world files of a call (§8.4). The default of five
# minutes is shorter than a tick, so the next call of a role would find nothing.
PROMPT_CACHE_TTL = "1h"


@dataclass(frozen=True)
class Limits:
    dossier_candidates: int = 40
    dossier_own: int = 25
    dossier_reserved_oldest: int = 4
    dossier_foreign_paths: int = 4
    summary_chars: int = 200
    body_words: int = 225
    canon_world: int = 40
    canon_boundaries: int = 15
    canon_decrees: int = 20
    canon_domain: int = 40
    canon_line_chars: int = 700
    tech_entries: int = 20
    notes_max: int = 30
    note_chars: int = 200
    texture_pool: int = 10
    texture_ticks: int = 10
    request_ticks: int = 3
    recently_ended_ticks: int = 5
    explore_files: int = 5
    explore_agents: int = 2
    max_turns: int = 50
    tool_batch_files: int = 40
    traits_max: int = 3
    imagined_items: int = 40
    recent_change_ticks: int = 3
    max_tokens: int = 16000
    genesis_max_tokens: int = 32000
    domain_max_tokens: int = 32000
    cut_off_retries: int = 2
    observations_max: int = 40
    observation_chars: int = 200
    explore_observation_rows: int = 1
    report_words: int = 1000
    headline_chars: int = 140
    headline_prompt_chars: int = 120  # what the prompts ask for; the margin absorbs a small overshoot
    genesis_entities: int = 40
    calls_per_tick: int = 16
    report_corrections: int = 3
    lint_revisions: int = 3
    followups_per_tick: int = 3
    audit_revisions: int = 3
    inquiries_per_step: int = 2
    call_retries: int = 1
    genesis_questions: int = 3
    genesis_corrections: int = 1
    choice_options: int = 3
    option_chars: int = 200
    brief_sentences: int = 3
    explore_questions: int = 1
    confirm_preflights: int = 1
    ongoing_shown: int = 7
    ongoing_rows: int = 5
    window_width: int = 1200
    window_height: int = 800
    load_rows: int = 5
    map_preview_px: int = 240
    button_width: int = 140
    hourglass_ms: int = 500
    span_min_days: int = 1
    span_max_years: int = 1000000
    span_edit_max: int = 99999999
    log_bytes: int = 5000000
    log_backups: int = 3
    close_wait_s: float = 30.0


# Chronicler calls with a prompt of their own that a cheaper model handles.
EASY_CHRONICLER_KINDS = ("intake", "span", "explore_answer", "genesis-turn", "genesis-world", "genesis-fix",
                         *(f"genesis-{r}" for r in DOMAIN_ROLES))


def chronicler_model_key(kind: str) -> str:
    """The key of `models` and `effort` that overrides the `chronicler` entry for one kind of call."""
    return f"chronicler_{kind}"


DEFAULT_MODELS: dict[str, str] = {
    **{r: "claude-haiku-5-5" for r in DOMAIN_ROLES},
    "continuity": "claude-sonnet-5-5",
    "chronicler": "claude-sonnet-5-5",
    **{chronicler_model_key(k): "claude-haiku-5-5" for k in EASY_CHRONICLER_KINDS},
}

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
TONE_DIR = Path(__file__).resolve().parent.parent / "tone"
LOGS_DIR = Path(__file__).resolve().parent.parent / "logs"

_MODEL_KEYS = frozenset(ROLES) | {"chronicler"} | {chronicler_model_key(k) for k in CHRONICLER_KINDS}

# Every agent and every kind of Chronicler call thinks at low effort unless the config file says otherwise.
DEFAULT_EFFORT: dict[str, str] = {key: "low" for key in sorted(_MODEL_KEYS)}


@dataclass(frozen=True)
class AppConfig:
    repo: Path
    agent: Path
    world: str
    branch: str = "master"
    remote: str = "origin"
    models: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_MODELS))
    effort: dict[str, str] = field(default_factory=dict)
    prompts_dir: Path = Path("prompts")
    limits: Limits = field(default_factory=Limits)
    units: str = "SI"
    tone_dir: Path = Path("tone")
    tone: str = "all-round"
    tone_note: str = ""

    @property
    def world_rel(self) -> str:
        """The world folder's path inside the repository: the repository root, so the empty string."""
        return ""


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
    tone_dir: Path = TONE_DIR
    tone: str = "all-round"
    tone_note: str = ""


def load_settings(path: Path | None = None) -> Settings:
    if path is None:
        env = os.environ.get("CHRONICLER_CONFIG")
        path = Path(env) if env else Path.home() / ".chronicler" / "chronicler.toml"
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
            if key not in _MODEL_KEYS:
                raise ValueError(f"unknown role: {key}")
    kwargs = {"worlds_home": Path(app["worlds_home"]) if "worlds_home" in app
              else Path.home() / "Chronicler" / "worlds"}
    for k in ("branch", "remote"):
        if k in app:
            kwargs[k] = app[k]
    for k in ("prompts_dir", "tone_dir"):
        if k in app:
            kwargs[k] = Path(app[k])
    logs_dir = os.environ.get("CHRONICLER_LOG_DIR") or app.get("logs_dir")
    if logs_dir:
        kwargs["logs_dir"] = Path(logs_dir)
    limits = Limits(**lim)
    tone, tone_note = load_tone(prefs_path(), limits.note_chars)
    return Settings(models={**DEFAULT_MODELS, **models}, effort={**DEFAULT_EFFORT, **effort}, limits=limits,
                    units=load_units(prefs_path()), tone=tone, tone_note=tone_note, **kwargs)


def world_config(s: Settings, world_id: str) -> AppConfig:
    return AppConfig(repo=s.worlds_home / world_id, agent=s.worlds_home / ".agents" / world_id,
                     world=world_id, branch=s.branch, remote=s.remote, models=dict(s.models),
                     effort=dict(s.effort), prompts_dir=s.prompts_dir, limits=s.limits, units=s.units,
                     tone_dir=s.tone_dir, tone=s.tone, tone_note=s.tone_note)
