"""One pass of the domain agents (tick) and one step of the world (spec §10.3)."""
import copy
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from .brief import build_brief, build_continuity_brief, select_recently_ended
from .call import CallContext, TickFailed, call_with_retry, run_agent_call, run_continuity_call
from .calendar import Calendar, Period, parse_date, period_dict
from .canon import parse_canon
from .chron import ChronEnv
from .config import AppConfig
from .dossier import Dossier, DossierItem, build_dossier, explore_dossier
from .gitops import Repo
from .inbox import InboxItem, load_inbox, save_inbox
from .index import archive_sweep, build_index, restore, write_index
from .packet import build_packet, call_summary, changed_domains
from .record import CallRecord, PassRecord, ids_in, last_reads, read_recent, write_record
from .policy import PathError, normalize_path
from .reports import latest_reports, reports_of_tick
from .roles import DISPLAY, DOMAIN_ROLES, owner_of
from .runner import CallFailed
from .state import load_state, save_state
from .verdict import Verdict
from .textio import load_yaml, read_text

if TYPE_CHECKING:
    from .step import StepState


@dataclass
class App:
    cfg: AppConfig
    repo: Repo
    client: object
    progress: Callable[[dict], None] = lambda e: None
    stop: threading.Event = field(default_factory=threading.Event)
    call_log: list[dict] = field(default_factory=list)
    # Plan 4 sets the hooks: the Chronicler model's end-of-tick call and the step's last work.
    end_of_tick: "Callable[[TickState, CallContext], None] | None" = None
    end_of_step: "Callable[[StepState], None] | None" = None
    # The Chronicler's choice of the requests to apply in the same tick: ids of the chosen items.
    followups: "Callable[[TickState, CallContext, list[InboxItem]], list[str]] | None" = None

    @property
    def env(self) -> ChronEnv:
        c = self.cfg
        return ChronEnv(self.client, c.models, c.effort, c.prompts_dir, c.limits, self.progress,
                        self.stop.is_set, self.call_log, c.units, c.tone_dir, c.tone, c.tone_note)

    @property
    def main_world(self) -> Path:
        return self.cfg.repo / self.cfg.world_rel

    @property
    def agent_world(self) -> Path:
        return self.cfg.agent / self.cfg.world_rel


def _world_yaml(world: Path) -> dict:
    return load_yaml(read_text(world / "world.yaml")) or {}


def _moves(d: dict | None) -> dict:
    d = d or {}
    return {k: list(d.get(k) or []) for k in ("archived", "revived", "restored")}


@dataclass
class TickState:
    """Everything a tick needs to stop after any stage and continue later (serializable)."""
    tick: int
    pass_id: str
    period: Period
    zero_time: bool
    mandatory: list[dict]
    roles: list[str]
    ran: list[str]
    call_no: int
    start_active: list[str]
    next_role: str | None
    notes: list[str]
    revivals: list[str]
    verdict: dict | None
    done: list[dict]
    calls: list[CallRecord] = field(default_factory=list)
    agents_done: bool = False
    spent: int = 0   # call attempts, the ceiling budget; `call_no` only names calls
    moves: dict = field(default_factory=lambda: {"archived": [], "revived": [], "restored": []})
    mode: str = "tick"   # "explore" for an Explore pass
    question: str | None = None   # the user's question of an Explore pass
    offered: list[dict] = field(default_factory=list)   # requests the Chronicler already chose among: `id`, `from`
    read_only: bool = False   # runtime only, not stored: an Explore pass while a step is paused
    answers: list[dict] = field(default_factory=list)   # runtime only, not stored: `role`, `answer` of the Explore agents so far
    log_start: int = 0   # runtime only: `len(app.call_log)` when the tick starts or continues

    def to_dict(self) -> dict:
        return copy.deepcopy({
            "tick": self.tick, "pass_id": self.pass_id,
            "period": {"start": str(self.period.start), "end": str(self.period.end)},
            "zero_time": self.zero_time, "mandatory": self.mandatory, "roles": self.roles,
            "ran": self.ran, "call_no": self.call_no,
            "start_active": self.start_active, "next_role": self.next_role, "notes": self.notes,
            "revivals": self.revivals, "verdict": self.verdict, "done": self.done,
            "agents_done": self.agents_done, "spent": self.spent, "moves": self.moves,
            "mode": self.mode, "question": self.question, "offered": self.offered,
        })

    @classmethod
    def from_dict(cls, d: dict) -> "TickState":
        d = copy.deepcopy(d)
        period = Period(parse_date(str(d["period"]["start"])), parse_date(str(d["period"]["end"])))
        return cls(tick=int(d["tick"]), pass_id=str(d["pass_id"]), period=period,
                   zero_time=bool(d["zero_time"]), mandatory=list(d["mandatory"] or []),
                   roles=list(d["roles"] or []),
                   ran=list(d["ran"] or []), call_no=int(d["call_no"]),
                   start_active=list(d["start_active"] or []), next_role=d.get("next_role"),
                   notes=list(d["notes"] or []), revivals=list(d["revivals"] or []),
                   verdict=d.get("verdict"), done=list(d["done"] or []),
                   agents_done=bool(d.get("agents_done", False)), spent=int(d.get("spent", 0)),
                   moves=_moves(d.get("moves")), mode=str(d.get("mode") or "tick"),
                   question=d.get("question"), offered=list(d.get("offered") or []))


@dataclass
class Paused:
    """The tick stopped on an Inquiry; `info` is what was written to `state.paused`."""
    info: dict


def make_ctx(app: App, cal: Calendar, ts: TickState) -> CallContext:
    world = app.main_world
    return CallContext(cfg=app.cfg, repo=app.repo, client=app.client, cal=cal, tick=ts.tick,
                       period=ts.period, index=build_index(world), inbox=load_inbox(world),
                       state=load_state(world), ran=list(ts.ran), call_no=ts.call_no, spent=ts.spent,
                       pass_id=ts.pass_id, progress=app.progress, stop=app.stop.is_set,
                       call_log=app.call_log, zero_time=ts.zero_time)


def _sync(ts: TickState, ctx: CallContext) -> None:
    ts.ran = list(ctx.ran)
    ts.call_no = ctx.call_no
    ts.spent = ctx.spent


def _finish_call(ts: TickState, ctx: CallContext, rec: CallRecord) -> None:
    ts.calls.append(rec)
    ts.done.append(call_summary(rec))
    _sync(ts, ctx)


def start_tick(app: App, cal: Calendar, period: Period, mandatory: list[dict]) -> TickState:
    cfg, repo, limits = app.cfg, app.repo, app.cfg.limits
    world = app.main_world
    end = str(period.end)
    state = load_state(world)
    tick = state.take("tick")
    inbox = load_inbox(world)
    index = build_index(world)
    start_notes: list[str] = []
    prev = read_recent(world, tick, 1)
    moves = _moves(None)
    for rid in (prev[0].get("revivals") or []) if prev else []:
        if rid in index.tombstones:
            restore(world, index, rid)
            moves["restored"].append(rid)
            start_notes.append(f"revived {rid}")
            index = build_index(world)
    moved, unlinks = archive_sweep(world, index)
    moves["archived"] = list(moved)
    for owner, linker, ended in unlinks:
        about = [linker, ended]
        if any(i.status == "pending" and i.kind == "unlink" and i.to == owner and i.about == about
               for i in inbox.items):
            continue
        inbox.add(tick, "archive", owner, "unlink", about, end, "archive",
                  f"{ended} has ended; move your link from {linker} to refs.")
    for entry in state.pop_due(period):
        inbox.add(tick, "schedule", entry["by"], "due", list(entry.get("about") or []),
                  entry["date"], "schedule", entry["what"])
    save_inbox(world, inbox)
    save_state(world, state)
    index = build_index(world)
    write_index(world, index)
    repo.commit_main(f"[{cfg.world}] T{tick} {end} | start")
    magic_none = str(_world_yaml(world).get("magic")) == "none"
    roles = [r for r in DOMAIN_ROLES if not (r == "arcana" and magic_none)]
    return TickState(
        tick=tick, pass_id=f"T{tick}", period=period, zero_time=False, mandatory=list(mandatory),
        roles=roles, ran=[], call_no=0,
        start_active=[i for i, r in index.active.items() if r.status == "active"],
        next_role=None, notes=start_notes, revivals=[], verdict=None, done=[], moves=moves,
        log_start=len(app.call_log))


def _brief_and_dossier(app: App, cal: Calendar, ts: TickState, ctx: CallContext, recent: list[dict],
                       role: str, pending: list, extra_seeds: list[str],
                       revision: list[str] | None = None, dossier: Dossier | None = None):
    limits = app.cfg.limits
    world = app.main_world
    world_notes = read_text(world / "world_notes.md") if (world / "world_notes.md").exists() else ""
    today = ts.period.end if ts.zero_time else ts.period.start
    seeds = [a for i in pending for a in i.about] + extra_seeds
    listed = [i for rf in latest_reports(world) for i in rf.entities]
    regions: list[str] = []
    for i in (i for rf in reports_of_tick(world, ts.tick) for i in rf.entities):
        r = ctx.index.active.get(i)
        if r is not None and r.region not in regions:
            regions.append(r.region)
    explore = ts.mode == "explore" and ts.question is not None
    if dossier is None and explore:
        dossier = explore_dossier(role, ctx.index, ts.question, limits)
    if dossier is None:
        dossier = build_dossier(
            role, ctx.index, cal, today, limits, seeds=seeds, regions=regions,
            recently_changed=list(ids_in(recent, "changed", limits.recent_change_ticks)),
            listed=listed, last_reads=last_reads(recent, role))
    recently_ended = select_recently_ended(
        ctx.index, ids_in(recent, "ended", limits.recently_ended_ticks), role,
        set(seeds) | set(listed))
    brief = build_brief(
        role=role, mode=ts.mode, question=ts.question, cal=cal, period=None if ts.zero_time else ts.period,
        mandatory=ts.mandatory, inbox=pending, state=ctx.state, world_notes=world_notes,
        dossier=dossier, recently_ended=recently_ended, revision=revision,
        date=str(ts.period.end) if ts.zero_time else None,
        answers=list(ts.answers) if explore and revision is None else None,
        paused=ts.read_only if explore and revision is None else None)
    return brief, dossier


def _recent(app: App, ts: TickState) -> list[dict]:
    limits = app.cfg.limits
    n_recent = max(limits.recent_change_ticks, limits.recently_ended_ticks)
    return read_recent(app.main_world, ts.tick, n_recent)


def run_agents(app: App, cal: Calendar, ts: TickState, ctx: CallContext) -> list[dict]:
    """Run the agents from `ts.next_role`. Returns the triggers of the first call that raised any
    (with `ts.next_role` set to the role after it, `None` after the last); `[]` when all ran."""
    limits = app.cfg.limits
    recent = _recent(app, ts)
    mandatory_about = [a for m in ts.mandatory for a in m.get("about") or []]
    if ts.agents_done:
        return []
    start = ts.roles.index(ts.next_role) if ts.next_role in ts.roles else 0
    for n in range(start, len(ts.roles)):
        role = ts.roles[n]
        if ctx.spent >= limits.calls_per_tick - 1:
            ts.notes.append(f"call ceiling of {limits.calls_per_tick} reached; "
                            f"agents from {role} on did not run")
            break
        ts.next_role = role
        pending = ctx.inbox.pending_for(role)
        brief, dossier = _brief_and_dossier(app, cal, ts, ctx, recent, role, pending, mandatory_about)
        own, foreign = [i.path for i in dossier.own], dossier.foreign_paths
        try:
            rec = call_with_retry(ctx, role, lambda: run_agent_call(ctx, role, brief, own, foreign, mode=ts.mode,
                                                       read_only=ts.read_only),
                                  ts.notes)
        finally:
            _sync(ts, ctx)
        _finish_call(ts, ctx, rec)
        if ts.mode == "explore":
            ts.answers.append({"role": role, "answer": rec.report["report"]})
        triggers = [{"question": q["question"], "boundary": q["boundary"], "agent": role,
                     "late": False} for q in rec.report.get("inquiries") or []]
        if triggers and ts.zero_time:
            ts.notes.extend(f"inquiry from {role}: {t['question']}" for t in triggers)
        elif triggers:
            ts.next_role = ts.roles[n + 1] if n + 1 < len(ts.roles) else None
            ts.agents_done = n + 1 == len(ts.roles)
            return triggers
    ts.next_role = None
    ts.agents_done = True
    return []


def run_followups(app: App, cal: Calendar, ts: TickState, ctx: CallContext) -> None:
    """Call again, once each, the earlier agents whose requests the Chronicler chose (§10.3 step 3)."""
    limits = app.cfg.limits
    seen = {o["id"] for o in ts.offered}
    items = [i for i in ctx.inbox.raised_in(ts.tick, ctx.ran) if i.id not in seen]
    if not items or app.followups is None:
        return
    ids = set(app.followups(ts, ctx, items))
    ts.offered += [{"id": i.id, "from": i.from_} for i in items]
    recent = _recent(app, ts)
    called = 0
    for role in ts.roles:
        mine = [i for i in items if i.id in ids and i.to == role]
        if not mine:
            continue
        if called >= limits.followups_per_tick:
            break
        if ctx.spent + 1 >= limits.calls_per_tick:
            ts.notes.append("call ceiling reached; follow-ups left for the next tick")
            break
        revision = [f"Apply the request {i.id} now: {i.text}" for i in mine]
        brief, dossier = _brief_and_dossier(app, cal, ts, ctx, recent, role, mine, [], revision)
        own, foreign = [i.path for i in dossier.own], dossier.foreign_paths
        try:
            rec = call_with_retry(
                ctx, role, lambda: run_agent_call(ctx, role, brief, own, foreign, mode="revision"),
                ts.notes)
        finally:
            _sync(ts, ctx)
        _finish_call(ts, ctx, rec)
        called += 1


def run_audit(app: App, cal: Calendar, ts: TickState, ctx: CallContext) -> Verdict:
    world = app.main_world
    period = None if ts.zero_time else period_dict(cal, ts.period)
    packet = build_packet(repo=app.repo, cfg=app.cfg, world=world, pass_id=ts.pass_id, period=period,
                          mandatory=ts.mandatory, calls=ts.done, inbox=ctx.inbox, index=ctx.index, tick=ts.tick,
                          today=ts.period.end)
    world_notes = read_text(world / "world_notes.md") if (world / "world_notes.md").exists() else ""
    brief = build_continuity_brief("audit", world_notes=world_notes, packet=packet)
    domains = changed_domains(ts.done)
    mandatory_ids = {m["id"] for m in ts.mandatory}
    general = world / "canon" / "general.md"
    boundary_ids = ({l.id for l in parse_canon(read_text(general), general=True).sections.get("boundaries", [])}
                    if general.is_file() else set())
    try:
        # The audit always runs, so it keeps no slot in reserve.
        verdict, rec = call_with_retry(
            ctx, "continuity",
            lambda: run_continuity_call(ctx, brief, "audit", changed_domains=domains,
                                        roles_in_pass=list(ctx.ran), mandatory_ids=mandatory_ids,
                                        boundary_ids=boundary_ids),
            ts.notes, reserve=0)
    finally:
        _sync(ts, ctx)
    _finish_call(ts, ctx, rec)
    ts.verdict = asdict(verdict)
    return verdict


def apply_verdict(app: App, cal: Calendar, ts: TickState, ctx: CallContext,
                  verdict: Verdict, step: "StepState | None" = None) -> list[dict]:
    """Serve the violations. Returns the late-trip triggers of the verdict."""
    limits = app.cfg.limits
    world = app.main_world
    recent = _recent(app, ts)
    by_path = {r.path: r.id for r in ctx.index.active.values()}
    first = verdict.inquiries[0]["agent"] if verdict.inquiries else None
    # A late trip that will pause the tick resets it, which discards any revision made now;
    # nothing is carried, and the re-run audit rules again.
    will_pause = (first is not None and not ts.zero_time and step is not None
                  and step.inquiries < limits.inquiries_per_step
                  and _raising_index(ts.done, first) is not None)
    for n, v in enumerate([] if will_pause else verdict.violations):
        text = f"{v['rule']}. The version that stands: {v['stands']}. Fix: {v['fix']}"
        file_id = by_path.get(v["file"])
        served = False
        if n < limits.audit_revisions and ctx.spent < limits.calls_per_tick:
            exists = _is_world_path(v["file"]) and (world / v["file"]).is_file()
            mine = exists and owner_of(v["file"]) == v["agent"]
            dossier = Dossier([DossierItem(file_id or Path(v["file"]).stem, v["file"], "violation")],
                              [], []) if mine else Dossier()
            revision = [f"{v['file']}: {v['rule']}. The version that stands: {v['stands']}. "
                        f"Fix: {v['fix']}"]
            brief, dossier = _brief_and_dossier(app, cal, ts, ctx, recent, v["agent"], [], [],
                                                revision, dossier)
            try:
                rec = run_agent_call(ctx, v["agent"], brief, [i.path for i in dossier.own], [],
                                     mode="revision")
                served = True
            except CallFailed as e:
                ts.notes.append(f"revision for {v['agent']} failed ({e.reason}); violation carried")
            finally:
                _sync(ts, ctx)
            if served:
                _finish_call(ts, ctx, rec)
        if not served:
            ctx.inbox.add(ts.tick, "continuity", v["agent"], "violation",
                          [file_id] if file_id else [], str(ts.period.end),
                          f"audit-{ts.pass_id}", text)
    save_inbox(world, ctx.inbox)
    ts.revivals = [r["id"] for r in verdict.revivals if r["approved"]]
    ts.moves["revived"] = _union_ids(ts.moves["revived"], ts.revivals)
    if ts.zero_time:
        ts.notes.extend(f"late inquiry: {q['agent']} {q['boundary']}" for q in verdict.inquiries)
        return []
    return [{"question": f"Late boundary trip by {DISPLAY[q['agent']]} on {q['boundary']}.",
             "boundary": q["boundary"], "agent": q["agent"], "late": True} for q in verdict.inquiries]


def _union_ids(old: list[str], new: list[str]) -> list[str]:
    return list(dict.fromkeys([*old, *new]))


def _pass_record(app: App, ts: TickState, ctx: CallContext, name: str | None = None,
                 paused: bool = False) -> PassRecord:
    by_path = {r.path: r.id for r in ctx.index.active.values()}
    changed: list[str] = []
    for s in ts.done:
        for p in s["merged"]:
            i = by_path.get(p)
            if i is not None and i not in changed:
                changed.append(i)
    ended = sorted(
        i for i in ts.start_active
        if i in ctx.index.tombstones or (i in ctx.index.active and ctx.index.active[i].status == "ended"))
    return PassRecord(tick=ts.tick, period=ts.period, open_threads=ctx.state.open_threads,
                      digest=ctx.state.last_tick_digest, calls=ts.calls, changed=changed,
                      ended=ended, notes=ts.notes, verdict=ts.verdict, revivals=ts.revivals,
                      name=name, paused=paused, moves=copy.deepcopy(ts.moves),
                      chronicler=[{k: e[k] for k in ("call", "started", "seconds", "usage")}
                                  for e in app.call_log[ts.log_start:] if e.get("kind") == "chronicler"])


def end_tick(app: App, cal: Calendar, ts: TickState, ctx: CallContext,
             name: str | None = None) -> PassRecord:
    cfg, repo, limits = app.cfg, app.repo, app.cfg.limits
    world = app.main_world
    end = str(ts.period.end)
    if not ts.zero_time:
        ctx.state.date = end
        ctx.state.age_texture(ts.tick, limits)
        if app.end_of_tick is not None:
            app.end_of_tick(ts, ctx)
    save_state(world, ctx.state)
    record = _pass_record(app, ts, ctx, name)
    app.call_log.append({"kind": "moves", **ts.moves})
    # A tick that was paused already has its record: the rest is appended to it.
    write_record(world, record, resume=True)
    write_index(world, ctx.index)
    repo.commit_main(f"[{cfg.world}] {ts.pass_id} {end} | "
                     + ("end of pass" if ts.zero_time else "end of tick"))
    return record


def _raising_index(done: list[dict], role: str) -> int | None:
    """Position in `done` of the last tick call of `role`."""
    found = [n for n, s in enumerate(done) if s["role"] == role and s["mode"] == "tick"]
    return found[-1] if found else None


def _maybe_pause(app: App, cal: Calendar, ts: TickState, ctx: CallContext,
                 step: "StepState | None", triggers: list[dict]) -> Paused | None:
    """Ask the first trigger as an Inquiry and pause the step, or defer them all at the cap."""
    cfg, repo, limits = app.cfg, app.repo, app.cfg.limits
    world = app.main_world
    first, rest = triggers[0], triggers[1:]
    raising = _raising_index(ts.done, first["agent"]) if first["agent"] else None
    if step is None or raising is None or step.inquiries >= limits.inquiries_per_step:
        ts.notes.extend(f"deferred inquiry from {t['agent']}: {t['question']}" for t in triggers)
        return None
    ts.notes.extend(f"deferred inquiry from {t['agent']}: {t['question']}" for t in rest)
    step.inquiries += 1
    if first["late"]:
        ts.revivals = []   # the reset discards this audit, so no revival of it is recorded
    id = f"I-{ctx.state.take('inquiry')}"
    ctx.state.paused = {
        "inquiry": {"id": id, "question": first["question"], "boundary": first["boundary"],
                    "agent": first["agent"]},
        "deferred": rest,
        "late": bool(first["late"]),
        "raise_base": ts.done[raising]["base"],
        "tick": ts.to_dict(),
        "step": {"prompts": list(step.prompts), "end": step.end, "inquiries": step.inquiries,
                 "span": dict(step.span), "tick": step.tick},
        "lead_up": [f"{DISPLAY[rf.role]}: {rf.headline}" for rf in reports_of_tick(world, ts.tick)],
    }
    write_record(world, _pass_record(app, ts, ctx, paused=True), resume=True)
    save_state(world, ctx.state)
    prompt = step.prompts[-1]
    repo.commit_main(f"[{cfg.world}] {ts.pass_id} {ts.period.end} | paused for {id}")
    repo.tag_prompt(prompt)
    repo.push_prompt(prompt)
    return Paused(ctx.state.paused)


def continue_tick(app: App, cal: Calendar, ts: TickState,
                  step: "StepState | None") -> PassRecord | Paused:
    """Run the rest of a started tick: agents from `ts.next_role`, follow-ups, audit, end."""
    ts.log_start = len(app.call_log)
    ctx = make_ctx(app, cal, ts)
    while triggers := run_agents(app, cal, ts, ctx):
        paused = _maybe_pause(app, cal, ts, ctx, step, triggers)
        if paused is not None:
            return paused
    run_followups(app, cal, ts, ctx)
    late = apply_verdict(app, cal, ts, ctx, run_audit(app, cal, ts, ctx), step)
    if late:
        paused = _maybe_pause(app, cal, ts, ctx, step, late)
        if paused is not None:
            return paused
    record = end_tick(app, cal, ts, ctx)
    if step is not None:
        step.tick = ts.tick
    return record


def run_tick(app: App, cal: Calendar, period: Period, mandatory=(),
             step: "StepState | None" = None) -> PassRecord | Paused:
    return continue_tick(app, cal, start_tick(app, cal, period, list(mandatory)), step)


def _is_world_path(path: str) -> bool:
    """A path named by a model is looked up only if it is a plain path inside the world folder."""
    try:
        return normalize_path(path) == path
    except PathError:
        return False


def cut_before(ts: TickState, role: str) -> None:
    """Forget the tick from the tick call of `role` on, so that `role` runs again (a late trip)."""
    ts.done = ts.done[:_raising_index(ts.done, role)]
    before = ts.roles[:ts.roles.index(role)]
    ts.ran = [r for r in ts.ran if r in before]
    ts.next_role = role
    ts.agents_done = False
    ts.verdict = None
    ts.revivals = []
    # The reset undoes every second call, so each pending request is offered to the choice again.
    ts.offered = []
    ts.spent = len(ts.done)   # the kept calls are the only ones that count; `call_no` keeps growing


def apply_answer(app: App, cal: Calendar, ts: TickState, ctx: CallContext, role: str,
                 id: str) -> None:
    """The raising agent applies the answer (already in `ts.mandatory`) in one revision call."""
    about = [a for m in ts.mandatory for a in m.get("about") or []]
    revision = [f"Apply the answer {id} to the question you raised."]
    brief, dossier = _brief_and_dossier(app, cal, ts, ctx, _recent(app, ts), role, [], about, revision)
    own, foreign = [i.path for i in dossier.own], dossier.foreign_paths
    try:
        # Like the audit, this revision always runs and is counted: no slot stays in reserve.
        rec = call_with_retry(
            ctx, role, lambda: run_agent_call(ctx, role, brief, own, foreign, mode="revision"), ts.notes,
            reserve=0)
    finally:
        _sync(ts, ctx)
    _finish_call(ts, ctx, rec)


def zero_pass_state(app: App, cal: Calendar, prompt: int, mandatory: list[dict],
                    roles: list[str]) -> TickState:
    """A zero-time pass: today only, the current tick number (not taken), only the named roles."""
    state = load_state(app.main_world)
    today = parse_date(state.date)
    return TickState(
        tick=int(state.counters["tick"]), pass_id=f"P{prompt}",
        period=Period(cal.add_days(today, -1), today), zero_time=True, mandatory=list(mandatory),
        roles=[r for r in DOMAIN_ROLES if r in roles], ran=[], call_no=0,
        start_active=[i for i, r in build_index(app.main_world).active.items() if r.status == "active"],
        next_role=None, notes=[], revivals=[], verdict=None, done=[],
        log_start=len(app.call_log))


def _zero_pass(app: App, cal: Calendar, prompt: int, kind: str, mandatory: list[dict],
               roles: list[str], question: str | None, read_only: bool) -> tuple[TickState, PassRecord | None]:
    world = app.main_world
    ts = zero_pass_state(app, cal, prompt, mandatory, roles)
    if question is not None:
        ts.mode, ts.question, ts.read_only = "explore", question, read_only
    ctx = make_ctx(app, cal, ts)
    run_agents(app, cal, ts, ctx)
    if question is not None and not any(c.merged for c in ts.calls):
        return ts, None   # an Explore pass that changed nothing is not audited and leaves no record
    verdict = run_audit(app, cal, ts, ctx)
    if question is not None and verdict.violations:
        ts.notes.append("audit 1: " + "; ".join(v["rule"] for v in verdict.violations))
    apply_verdict(app, cal, ts, ctx, verdict)
    if question is not None and verdict.violations:
        again = run_audit(app, cal, ts, ctx)
        if again.violations:
            raise TickFailed("continuity", "explore_failed", "; ".join(v["rule"] for v in again.violations))
    for rid in ts.revivals:
        if rid in ctx.index.tombstones:
            restore(world, ctx.index, rid)
            ts.moves["restored"].append(rid)
            ctx.index = build_index(world)
    return ts, end_tick(app, cal, ts, ctx, name=f"ticks/P-{prompt:04d}-{kind}.md")


def run_zero_pass(app: App, cal: Calendar, prompt: int, kind: str, mandatory: list[dict],
                  roles: list[str], *, question: str | None = None) -> PassRecord:
    """With a `question` the agents run in `explore` mode and a failed audit is judged once more
    after its revisions (§10.6); a second failure raises `TickFailed`."""
    return _zero_pass(app, cal, prompt, kind, mandatory, roles, question, False)[1]


def run_detail(app: App, cal: Calendar, prompt: int, roles: list[str], question: str, *,
               read_only: bool = False) -> tuple[list[dict], PassRecord | None]:
    """The Explore pass: the answers of the agents (`role`, `answer`) and the pass record, or `None`
    when no call merged a file (§10.6)."""
    ts, record = _zero_pass(app, cal, prompt, "explore", [], roles, question, read_only)
    return ts.answers, record
