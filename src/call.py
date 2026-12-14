"""A call with tools: one conversation, its corrections and lint revisions, and its second run (§8.3, §8.6)."""
import base64
import time
from collections.abc import Callable
from datetime import datetime, timezone

from .chron import parse_answer
from .engine import App
from .inputs import world_block
from .logs import log_call, log_invalid
from .prompts import compose_system
from .runner import CallFailed, Conversation, Stopped
from .tools import WorldTools

_INVALID = "Your answer is invalid. Fix these errors and return the whole JSON answer:"
_LINT = "The files have these problems. Fix them with your tools, then return the whole JSON answer again:"
_USER_TOOLS = ("ask_user", "clarify")


def run_world_call(app: App, kind: str, *, make_tools: Callable[[dict], WorldTools],
                   make_input: Callable[[dict], str], schema: dict, check: Callable[[dict], list[str]],
                   lint: Callable[[dict, WorldTools], list[str]], reset: Callable[[], None],
                   images: list[tuple[str, bytes]] = ()) -> tuple[dict, WorldTools]:
    """The answer of the call and the tools of the run that gave it. A run that fails is followed by another one
    after `reset`, which gets what the user has settled; the failure of the last run is raised."""
    system = compose_system(app.cfg.prompts_dir, kind, app.cfg.units)
    settled: dict = {"inquiries": [], "clarification": None}
    for run in range(app.limits.call_retries + 1):
        if run:
            reset()
        tools = make_tools(settled)
        try:
            answer = _run(app, kind, system, tools, _content(make_input(settled), images), schema, check, lint)
            return answer, tools
        except CallFailed:
            if run == app.limits.call_retries:
                raise
            settled = tools.settled_now()


def _content(text: str, images: list[tuple[str, bytes]]) -> str | list[dict]:
    if not images:
        return text
    return [{"type": "text", "text": text}] + [
        {"type": "image", "source": {"type": "base64", "media_type": media,
                                     "data": base64.b64encode(data).decode("ascii")}}
        for media, data in images]


def _paths(args: object) -> list[str]:
    """The paths a tool was asked to read or change; the arguments are a model's and may have any form."""
    if not isinstance(args, dict):
        return []
    found = []
    for key in ("files", "edits", "paths"):
        items = args.get(key)
        for item in items if isinstance(items, list) else []:
            path = item.get("path") if isinstance(item, dict) else item
            if isinstance(path, str) and path not in found:
                found.append(path)
    return found


def _announce_answers(tools: WorldTools, progress: Callable[[dict], None]) -> None:
    """Report that the user has answered. The conversation reports a tool only before it runs, so the call of
    this run's tools is wrapped."""
    call = tools.call

    def announced(name: str, args) -> str:
        result = call(name, args)
        if name in _USER_TOOLS:
            progress({"kind": "phase", "phase": "answered"})
        return result

    tools.call = announced


def _run(app: App, kind: str, system: str, tools: WorldTools, content: str | list[dict], schema: dict,
         check: Callable[[dict], list[str]], lint: Callable[[dict, WorldTools], list[str]]) -> dict:
    """One run of the call: its conversation, the corrections, the revisions and the call entry."""
    limits = app.limits
    app.progress({"kind": "call", "call": kind})
    _announce_answers(tools, app.progress)
    conversation = Conversation(
        app.client, app.cfg.models[kind], system, limits, tools=tools, world_context=world_block(app.world),
        effort=app.cfg.effort.get(kind), stop=app.stop.is_set, max_tokens=limits.world_max_tokens, label=kind,
        on_tool=lambda name, args: app.progress({"kind": "tool", "tool": name, "paths": _paths(args)}))
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0 = time.monotonic()
    found: list[str] = []
    failed = detail = None
    try:
        raw = conversation.ask(content, schema)
        corrections = revisions = 0
        while True:
            app.progress({"kind": "phase", "phase": "saving"})
            answer, errors = parse_answer(raw, schema, check)
            if errors:
                found += errors
                log_invalid(kind, "answer", errors, corrections + 1, limits.answer_corrections + 1)
                if corrections == limits.answer_corrections:
                    raise CallFailed("invalid_answer", "; ".join(errors))
                corrections += 1
                heading = _INVALID
            else:
                errors = lint(answer, tools)
                if not errors:
                    return answer
                found += errors
                log_invalid(kind, "tree", errors, revisions + 1, limits.lint_revisions + 1)
                if revisions == limits.lint_revisions:
                    raise CallFailed("lint", "; ".join(errors))
                revisions += 1
                app.progress({"kind": "phase", "phase": "lint"})
                heading = _LINT
            raw = conversation.reply("\n".join([heading, *(f"- {e}" for e in errors)]))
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
                 "tools": dict(conversation.tool_counts),
                 "written": list(tools.written),
                 "history_read": list(tools.reads),
                 "history_added": len(tools.added),
                 "errors": found}
        if failed:
            entry["failed"] = failed
            if detail:
                entry["failed_detail"] = detail
        app.call_log.append(entry)
        log_call(entry)
