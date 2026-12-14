"""A call without tools: one structured question, validated, corrected, retried and logged (§8.2, §8.6)."""
import base64
import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator

from .config import Limits
from .logs import log_call, log_invalid
from .prompts import compose_system
from .runner import CallFailed, Conversation, Stopped
from .textio import dump_yaml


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


def parse_answer(raw: str, schema: dict, check=None) -> tuple[dict | None, list[str]]:
    """The answer and what is wrong with it. `check` runs only on an answer that fits the schema."""
    try:
        data = json.loads(raw.strip())
    except json.JSONDecodeError as e:
        return None, [f"invalid JSON: {e}"]
    if not isinstance(data, dict):
        return None, ["the answer must be a JSON object"]
    errors = [f"{'/'.join(str(p) for p in e.absolute_path) or '(answer)'}: {e.message}"
              for e in Draft202012Validator(schema).iter_errors(data)]
    if not errors and check is not None:
        errors = list(check(data))
    return data, errors


def ask(env: ChronEnv, kind: str, payload: dict, schema: dict, *,
        check: Callable[[dict], list[str]] | None = None,
        images: list[tuple[str, bytes]] = ()) -> dict:
    """The answer of the call. A call that fails is run once more from scratch; the second failure is raised."""
    env.progress({"kind": "call", "call": kind})
    text = f"Your input:\n\n```yaml\n{dump_yaml(payload)}```\n"
    content: str | list[dict] = text
    if images:
        content = [{"type": "text", "text": text}] + [
            {"type": "image", "source": {"type": "base64", "media_type": media,
                                         "data": base64.b64encode(data).decode("ascii")}}
            for media, data in images]
    system = compose_system(env.prompts_dir, kind, env.units)
    for _ in range(env.limits.call_retries):
        try:
            return _run(env, kind, system, content, schema, check)
        except CallFailed:
            pass
    return _run(env, kind, system, content, schema, check)


def _run(env: ChronEnv, kind: str, system: str, content: str | list[dict], schema: dict, check) -> dict:
    """One run of the call: its conversation, the corrections and the call entry."""
    conversation = Conversation(env.client, env.models[kind], system, env.limits, effort=env.effort.get(kind),
                                stop=env.stop, label=kind)
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0 = time.monotonic()
    failed = detail = None
    try:
        raw = conversation.ask(content, schema)
        attempts = env.limits.answer_corrections + 1
        for attempt in range(1, attempts + 1):
            data, errors = parse_answer(raw, schema, check)
            if not errors:
                return data
            log_invalid(kind, "answer", errors, attempt, attempts)
            if attempt == attempts:
                raise CallFailed("invalid_answer", "; ".join(errors))
            raw = conversation.reply("Your answer is invalid. Fix these errors and return the whole "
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
        entry = {"kind": kind, "started": started,
                 "seconds": round(time.monotonic() - t0, 3),
                 "model_seconds": round(conversation.model_seconds, 3),
                 "usage": {"input": conversation.usage.total_input, "output": conversation.usage.output},
                 "tools": dict(conversation.tool_counts)}
        if failed:
            entry["failed"] = failed
            if detail:
                entry["failed_detail"] = detail
        env.call_log.append(entry)
        log_call(entry)
