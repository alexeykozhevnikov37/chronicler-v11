"""One agent call from a git call branch to master (spec §10.1)."""
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TypeVar

from .brief import render_brief
from .calendar import Calendar, Period, period_dict
from .config import AppConfig
from .gitops import Repo
from .inbox import Inbox, save_inbox
from .index import Index, build_index, write_index
from .lint import lint_call, passing_files
from .logs import log_call, log_invalid
from .prompts import compose_system, read_prompt, role_prompt_name
from .record import CallRecord, debug_entry
from .report import REPORT_SCHEMA, ReportError, parse_report, validate_report
from .reports import append_correction, write_report, write_verdict_report
from .roles import DISPLAY, owner_of
from .runner import AgentSession, CallFailed
from .state import State, save_state
from .tools import ToolBox, minimal_set, shared_files
from .verdict import VERDICT_SCHEMA, Verdict, validate_verdict

T = TypeVar("T")

NOTE_PARTIAL = "lint failed after revision; merged only passing files"
NOTE_REVISION_INVALID = "the report after the lint revision was invalid; kept the earlier report"


@dataclass
class CallContext:
    cfg: AppConfig
    repo: Repo
    client: object
    cal: Calendar
    tick: int
    period: Period
    index: Index
    inbox: Inbox
    state: State
    ran: list[str] = field(default_factory=list)
    call_no: int = 0
    spent: int = 0  # call attempts so far: the ceiling budget; `call_no` only names calls
    pass_id: str = ""
    progress: Callable[[dict], None] = lambda e: None
    stop: Callable[[], bool] = lambda: False
    call_log: list[dict] = field(default_factory=list)
    zero_time: bool = False  # a zero-time pass writes no report file

    def __post_init__(self):
        if not self.pass_id:
            self.pass_id = f"T{self.tick}"


def commit_subject(world: str, pass_id: str, end: str, role: str, headline: str, *, mode: str = "tick") -> str:
    summary = headline.strip() or ("correction." if mode == "revision" else "quiet period.")
    return f"[{world}] {pass_id} {end} | {DISPLAY.get(role, role.capitalize())}: {summary}"


def load_system_prompt(prompts_dir: Path, role: str, mode: str = "tick", units: str | None = None) -> str:
    """The system prompt of a call. An explore call to a domain agent and a preflight call to Continuity
    have prompts of their own, which replace the role's prompt. With `units` the text about the measuring
    system goes first. A missing file raises at once."""
    name = role_prompt_name(role, mode)
    return read_prompt(prompts_dir, name) if units is None else compose_system(prompts_dir, name, units)


def _bullets(items: list[str]) -> str:
    return "\n".join(f"- {i}" for i in items)


class TickFailed(Exception):
    def __init__(self, role: str, reason: str, detail: str = ""):
        super().__init__(f"{role} call failed ({reason}): {detail}" if detail else f"{role} call failed ({reason})")
        self.role = role
        self.reason = reason
        self.detail = detail


def call_with_retry(ctx: CallContext, role: str, fn: Callable[[], T], notes: list[str],
                    reserve: int = 1) -> T:
    """Run `fn`, retrying a failed call while a call slot is left (`reserve` slots stay free)."""
    attempts = ctx.cfg.limits.call_retries + 1
    for n in range(attempts):
        try:
            return fn()
        except CallFailed as e:
            if n == attempts - 1:
                raise TickFailed(role, e.reason, e.detail) from e
            if ctx.spent + reserve >= ctx.cfg.limits.calls_per_tick:
                notes.append(f"{role} call failed ({e.reason}); no call slot left to retry")
                raise TickFailed(role, e.reason, e.detail) from e
            notes.append(f"{role} call failed ({e.reason}); retried")
    raise AssertionError("unreachable")


def _converse(session: AgentSession, first_text: str, check: Callable, limits, noun: str, label: str):
    """Parse-validate-correct loop shared by reports and verdicts."""
    return _correct(session, session.start(first_text), check, limits, noun, label)


def _correct(session: AgentSession, text: str, check: Callable, limits, noun: str, label: str):
    """Validate the answer `text`; while it is invalid, ask the model to fix it, up to `report_corrections`
    times. An answer still invalid after that raises `CallFailed`."""
    attempts = limits.report_corrections + 1
    result, errors = check(text)
    for attempt in range(1, attempts):
        if not errors:
            break
        log_invalid(label, noun, errors, attempt, attempts)
        result, errors = check(session.reply(
            f"Your {noun} is invalid. Fix these errors and return the whole JSON {noun}:\n"
            + _bullets(errors)))
    if errors:
        log_invalid(label, noun, errors, attempts, attempts)
        raise CallFailed("invalid_report", "; ".join(errors))
    return result


def _lint_revise_merge(ctx: CallContext, name: str, role: str, mode: str, box: ToolBox,
                       session: AgentSession, check: Callable, result, dossier_own: list[str],
                       notes: list[str], subject_of: Callable, noun: str):
    """Lint the call branch, allow the lint revisions, merge. Returns (result, merged, commit)."""
    cfg, repo, limits = ctx.cfg, ctx.repo, ctx.cfg.limits
    main_w, agent_w = cfg.repo / cfg.world_rel, cfg.agent / cfg.world_rel

    def lint():
        repo.commit_call(f"[{cfg.world}] {name}")
        changed = repo.changed_files(name, under=cfg.world_rel)
        errs = lint_call(role, mode, main_w, agent_w, changed, ctx.index, limits,
                         period=ctx.period, dossier_own=dossier_own)
        return changed, errs

    changed, lint_errors = lint()
    for _ in range(limits.lint_revisions):
        if not lint_errors:
            break
        box.begin_revision()
        text = session.reply(
            f"The lint found these errors. Fix only these, then return "
            f"the whole JSON {noun} again:\n"
            + _bullets([f"{e.path}: {e.rule}: {e.message}" for e in lint_errors]))
        try:
            result = _correct(session, text, check, limits, noun, name)
        except CallFailed as e:
            if e.reason != "invalid_report":
                raise
            notes.append(NOTE_REVISION_INVALID)
        changed, lint_errors = lint()
    blocking = [e for e in lint_errors if e.rule == "observations"] if mode == "tick" else []
    if blocking:
        raise CallFailed("observations", "; ".join(e.message for e in blocking))
    partial = bool(lint_errors)
    merged = passing_files(changed, lint_errors) if partial else changed
    if partial:
        notes.append(NOTE_PARTIAL)
    commit = repo.merge_call(name, subject_of(result), only=merged if partial else None,
                             under=cfg.world_rel)
    return result, merged, commit


def _failed_entry(name: str, role: str, mode: str, started: str, seconds: float,
                  session: AgentSession | None, reason: str, box: ToolBox | None = None,
                  brief: dict | None = None, detail: str = "") -> dict:
    u = session.usage if session is not None else None
    dossier = (brief or {}).get("dossier") or {}
    return {"kind": "agent", "name": name, "role": role, "mode": mode, "started": started,
            "seconds": seconds, "model_seconds": session.model_seconds if session else 0.0,
            "usage": {"input": u.total_input if u else 0, "output": u.output if u else 0},
            "minimal": [], "reads": [], "written": [], "merged": [], "notes": [], "failed": reason, "failed_detail": detail,
            "dossier": [{"path": d.get("path", ""), "reason": d.get("reason", "")} for d in dossier.get("own") or []],
            "foreign": list((dossier.get("foreign") or {}).get("paths") or []),
            "failed_reads": [{"path": f.path, "reason": f.reason} for f in (box.failed_reads if box else [])],
            "tools": dict(session.tool_counts) if session is not None else {}}


def _log_entry(ctx: CallContext, entry: dict) -> None:
    ctx.call_log.append(entry)
    log_call(entry)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def run_agent_call(ctx: CallContext, role: str, brief: dict, dossier_own: list[str],
                   dossier_foreign: list[str], mode: str = "tick", *,
                   read_only: bool = False) -> CallRecord:
    cfg, repo, limits = ctx.cfg, ctx.repo, ctx.cfg.limits
    main_w, agent_w = cfg.repo / cfg.world_rel, cfg.agent / cfg.world_rel
    end = str(ctx.period.end)

    ctx.call_no += 1
    ctx.spent += 1
    name = f"{ctx.pass_id}-{ctx.call_no}-{role}"
    ctx.progress({"kind": "agent", "role": role, "mode": mode})
    started, t0 = _now(), time.monotonic()
    session = None
    box = None
    repo.commit_main(f"[{cfg.world}] {ctx.pass_id} {end} | app")
    base = repo.start_call(name)
    try:
        minimal = minimal_set(role, dossier_own, dossier_foreign, shared=shared_files(agent_w))
        box = ToolBox(role, agent_w, minimal, mode, limits, read_only=read_only, today=end)
        session = AgentSession(ctx.client, cfg.models[role], load_system_prompt(cfg.prompts_dir, role, mode, cfg.units),
                               box, limits, cfg.effort.get(role), output_schema=REPORT_SCHEMA,
                               stop=ctx.stop, name=name, max_tokens=limits.domain_max_tokens)
        notes: list[str] = []
        pending = {i.id for i in ctx.inbox.pending_for(role)}

        def check(text: str):
            try:
                data = parse_report(text)
            except ReportError as e:
                return None, [str(e)]
            known = set(ctx.index.active) | set(ctx.index.tombstones)
            known |= {Path(p).stem for p in box.written if owner_of(p) is not None}
            return validate_report(data, mode=mode, period=ctx.period,
                                   cal=ctx.cal, ran_before=ctx.ran, pending_ids=pending, limits=limits,
                                   known_ids=known)

        report = _converse(session, render_brief(brief), check, limits, "report", name)
        report, merged, commit = _lint_revise_merge(
            ctx, name, role, mode, box, session, check, report, dossier_own, notes,
            lambda r: commit_subject(cfg.world, ctx.pass_id, end, role, r.headline, mode=mode), "report")
        repo.finish_call(name)
    except Exception as e:
        repo.discard_call(name)
        if isinstance(e, CallFailed):
            _log_entry(ctx, _failed_entry(name, role, mode, started, time.monotonic() - t0,
                                          session, e.reason, box=box, brief=brief, detail=e.detail))
        raise

    for it in report.inbox_done:
        ctx.inbox.answer(it["id"], it["result"], it.get("note") or "")
    for it in report.inbox_out:
        ctx.inbox.add(ctx.tick, role, it["to"], "effect", it["about"], it["when"], name, it["text"])
    ctx.state.add_schedule(report.schedule, by=role)
    if not ctx.zero_time:
        (write_report if mode == "tick" else append_correction)(
            main_w, role, ctx.tick, period_dict(ctx.cal, ctx.period), report)
    save_inbox(main_w, ctx.inbox)
    save_state(main_w, ctx.state)
    ctx.index = build_index(main_w)
    write_index(main_w, ctx.index)
    if role not in ctx.ran:
        ctx.ran.append(role)

    rec = CallRecord(name=name, role=role, mode=mode, brief=brief, minimal=minimal,
                     reads=list(box.read_log), written=list(box.written), report=asdict(report),
                     merged=merged, usage=session.usage, turns=session.turns, notes=notes,
                     base=base, commit=commit, started=started, seconds=time.monotonic() - t0,
                     model_seconds=session.model_seconds, failed_reads=list(box.failed_reads),
                     tools=dict(session.tool_counts))
    _log_entry(ctx, debug_entry(rec))
    return rec


def run_continuity_call(ctx: CallContext, brief: dict, mode: str, *, changed_domains: list[str],
                        roles_in_pass: list[str], mandatory_ids: set[str],
                        boundary_ids: frozenset[str] | set[str] = frozenset()) -> tuple[Verdict, CallRecord]:
    cfg, repo, limits = ctx.cfg, ctx.repo, ctx.cfg.limits
    main_w, agent_w = cfg.repo / cfg.world_rel, cfg.agent / cfg.world_rel
    end = str(ctx.period.end)
    role = "continuity"

    ctx.call_no += 1
    ctx.spent += 1
    name = f"{ctx.pass_id}-{ctx.call_no}-{role}"
    ctx.progress({"kind": "agent", "role": role, "mode": mode})
    started, t0 = _now(), time.monotonic()
    session = None
    box = None
    repo.commit_main(f"[{cfg.world}] {ctx.pass_id} {end} | app")
    base = repo.start_call(name)
    try:
        minimal = minimal_set(role, [], [], changed_domains)
        box = ToolBox(role, agent_w, minimal, mode, limits)
        session = AgentSession(ctx.client, cfg.models[role], load_system_prompt(cfg.prompts_dir, role, mode, cfg.units),
                               box, limits, cfg.effort.get(role), output_schema=VERDICT_SCHEMA,
                               stop=ctx.stop, name=name)
        notes: list[str] = []

        def check(text: str):
            try:
                data = parse_report(text)
            except ReportError as e:
                return None, [str(e)]
            return validate_verdict(data, mode=mode, roles_in_pass=roles_in_pass,
                                    mandatory_ids=mandatory_ids, index=ctx.index,
                                    boundary_ids=boundary_ids)

        verdict = _converse(session, render_brief(brief), check, limits, "verdict", name)
        merged: list[str] = []
        commit = None
        if mode == "audit":
            def subject_of(v: Verdict) -> str:
                outcome = "pass" if v.result == "pass" else f"fail, {len(v.violations)} violations"
                return f"[{cfg.world}] {ctx.pass_id} {end} | Continuity: {outcome}"

            verdict, merged, commit = _lint_revise_merge(
                ctx, name, role, mode, box, session, check, verdict, [], notes, subject_of, "verdict")
        repo.discard_call(name)
    except Exception as e:
        repo.discard_call(name)
        if isinstance(e, CallFailed):
            _log_entry(ctx, _failed_entry(name, role, mode, started, time.monotonic() - t0,
                                          session, e.reason, box=box, brief=brief, detail=e.detail))
        raise

    if commit is not None:
        ctx.index = build_index(main_w)
        write_index(main_w, ctx.index)
    if mode == "audit" and not ctx.zero_time:
        write_verdict_report(main_w, ctx.tick, period_dict(ctx.cal, ctx.period), asdict(verdict))
    rec = CallRecord(name=name, role=role, mode=mode, brief=brief, minimal=minimal,
                     reads=list(box.read_log), written=list(box.written) if mode == "audit" else [],
                     report=asdict(verdict), merged=merged, usage=session.usage, turns=session.turns,
                     notes=notes, base=base, commit=commit, started=started,
                     seconds=time.monotonic() - t0, model_seconds=session.model_seconds,
                     failed_reads=list(box.failed_reads),
                     tools=dict(session.tool_counts))
    _log_entry(ctx, debug_entry(rec))
    return verdict, rec
