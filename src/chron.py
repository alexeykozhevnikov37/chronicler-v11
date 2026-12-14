"""Chronicler model calls: one structured question, validated, corrected and logged (§15)."""
import base64
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from .config import Limits, chronicler_model_key
from .logs import log_call, log_invalid
from .prompts import CHRONICLER_KINDS, chronicler_prompt_name, compose_system, tone_guideline
from .report import ReportError, parse_report
from .runner import CallFailed, ChronSession, Stopped
from .state import load_state
from .textio import dump_yaml, load_yaml, read_text
from .tools import RollTool

KINDS = CHRONICLER_KINDS


@dataclass
class ChronEnv:
    client: object
    models: dict
    effort: dict
    prompts_dir: Path
    limits: Limits
    progress: Callable[[dict], None]
    stop: Callable[[], bool]
    call_log: list[dict]
    units: str = "SI"
    tone_dir: Path | None = None
    tone: str = "all-round"
    tone_note: str = ""


def guideline(env: ChronEnv) -> str:
    """The tone guideline the user's setting asks for; empty when it has no text."""
    return tone_guideline(env.tone_dir, env.tone, env.tone_note)


def prompt_path(prompts_dir: Path, kind: str) -> Path:
    return Path(prompts_dir) / chronicler_prompt_name(kind)


def _errors(raw: str, validator: Draft202012Validator, check) -> tuple[dict | None, list[str]]:
    try:
        data = parse_report(raw)
    except ReportError as e:
        return None, [str(e)]
    errors = [f"{'/'.join(str(p) for p in e.absolute_path) or '(answer)'}: {e.message}"
              for e in validator.iter_errors(data)]
    if not errors and check is not None:
        errors = list(check(data))
    return data, errors


def ask(env: ChronEnv, kind: str, payload: dict, schema: dict, *,
        check: Callable[[dict], list[str]] | None = None,
        images: list[tuple[str, bytes]] = (),
        roll: RollTool | None = None, guideline: str = "",
        max_tokens: int | None = None, role: str | None = None) -> dict:
    # With a role the waiting text is that of the domain being written (spec §17.2).
    env.progress({"kind": "chronicler", "call": kind} if role is None
                 else {"kind": "agent", "role": role, "mode": "genesis"})
    text = f"Your input:\n\n```yaml\n{dump_yaml(payload)}```\n"
    if guideline:
        text = "Tone guideline:\n\n" + guideline.rstrip("\n") + "\n\n" + text
    content: str | list[dict] = text
    if images:
        content = [{"type": "text", "text": text}] + [
            {"type": "image", "source": {"type": "base64", "media_type": media,
                                         "data": base64.b64encode(data).decode("ascii")}}
            for media, data in images]
    system = compose_system(env.prompts_dir, chronicler_prompt_name(kind), env.units)
    model_key = chronicler_model_key(kind)
    session = ChronSession(env.client, env.models.get(model_key, env.models["chronicler"]), system,
                           env.limits, env.effort.get(model_key, env.effort.get("chronicler")), env.stop, roll, max_tokens, label=kind)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0 = time.monotonic()
    failed = detail = None
    try:
        validator = Draft202012Validator(schema)
        raw = session.ask(content, schema)
        for attempt in range(env.limits.report_corrections + 1):
            data, errors = _errors(raw, validator, check)
            if not errors:
                return data
            log_invalid(kind, "answer", errors, attempt + 1, env.limits.report_corrections + 1)
            if attempt == env.limits.report_corrections:
                raise CallFailed("invalid_report", "; ".join(errors))
            raw = session.reply("Your answer is invalid. Fix these errors and return the whole "
                                "JSON answer:\n" + "\n".join(f"- {e}" for e in errors))
    except CallFailed as e:
        failed, detail = e.reason, e.detail
        raise
    except Stopped:
        failed = "stopped"
        raise
    except Exception as e:
        failed = type(e).__name__
        raise
    finally:
        entry = {"kind": "chronicler", "call": kind, "started": started,
                 "seconds": round(time.monotonic() - t0, 3),
                 "model_seconds": round(session.model_seconds, 3),
                 "usage": {"input": session.usage.total_input, "output": session.usage.output},
                 "tools": dict(session.tool_counts)}
        if failed:
            entry["failed"] = failed
            if detail:
                entry["failed_detail"] = detail
        env.call_log.append(entry)
        log_call(entry)


def _text(path: Path) -> str:
    return read_text(path) if path.is_file() else ""


def context(world: Path) -> dict:
    world = Path(world)
    state = asdict(load_state(world))
    state.pop("paused", None)
    entries = sorted((world / "chronicle").glob("*.md")) if (world / "chronicle").is_dir() else []
    return {
        "world": load_yaml(_text(world / "world.yaml")) or {},
        "world_notes": _text(world / "world_notes.md"),
        "state": state,
        "canon_general": _text(world / "canon" / "general.md"),
        "recent_chronicle": [read_text(f) for f in entries[-2:]],
    }
