"""The Chronicler's two judgments wired into the engine: the end-of-tick digest and status
items, and the chronicle entry of a step (§7.8, §10.3, §11)."""
from dataclasses import asdict
from functools import partial
from pathlib import Path

from . import chron
from .call import CallContext
from .decree import canon_ids
from .inbox import InboxItem
from .index import build_index
from .record import read_recent
from .reports import reports_of_tick
from .state import load_state
from .step import StepState
from .textio import dump_yaml, read_text, write_text
from .tick import App, TickState

_STR = {"type": "string"}
_IDS = {"type": "array", "items": _STR}
_ITEMS = {"type": "array", "items": {
    "type": "object", "required": ["entity", "what"], "additionalProperties": False,
    "properties": {"entity": _STR, "what": _STR}}}

_TICK_SCHEMA = {
    "type": "object",
    "required": ["digest", "open_threads", "texture", "used_texture", "ongoing_shown"],
    "additionalProperties": False,
    "properties": {"digest": _STR, "open_threads": _STR, "texture": _IDS, "used_texture": _IDS,
                   "ongoing_shown": _ITEMS}}

_CHRONICLE_SCHEMA = {
    "type": "object", "required": ["title", "narrative", "facts_used"], "additionalProperties": False,
    "properties": {"title": _STR, "narrative": _STR, "facts_used": _IDS}}


def _ongoing(world: Path) -> list[dict]:
    return [{"entity": r.id, "name": r.name, "what": o["what"], "since": o["since"]}
            for r in build_index(world).active.values() if r.status == "active"
            for o in r.ongoing]


def _report_items(world: Path, tick: int) -> list[dict]:
    return [{"role": r.role, "headline": r.headline, "report": r.text, "entities": r.entities,
             "corrections": r.corrections}
            for r in reports_of_tick(world, tick)]


def end_of_tick(app: App, ts: TickState, ctx: CallContext) -> None:
    world, limits, state = app.main_world, app.cfg.limits, ctx.state
    pool_ids = {t["id"] for t in state.texture_pool}
    pool_texts = {t["text"] for t in state.texture_pool}
    ongoing = _ongoing(world)
    known = {(o["entity"], o["what"]) for o in ongoing}

    def check(data: dict) -> list[str]:
        errors = []
        for line in data["texture"]:
            if not line.strip():
                errors.append("a texture line is empty")
            elif len(line) > limits.summary_chars:
                errors.append(f"texture line {line[:30]!r} is {len(line)} characters, over {limits.summary_chars}")
            elif line in pool_texts:
                errors.append(f"texture line {line[:30]!r} is already in the texture pool")
        if len(set(data["texture"])) != len(data["texture"]):
            errors.append("texture repeats a line")
        if len(data["texture"]) > limits.texture_pool:
            errors.append(f"texture has more than {limits.texture_pool} lines")
        errors += [f"used_texture id {i!r} is not in the texture pool"
                   for i in data["used_texture"] if i not in pool_ids]
        if len(set(data["used_texture"])) != len(data["used_texture"]):
            errors.append("used_texture lists an id twice")
        shown = [(i["entity"], i["what"]) for i in data["ongoing_shown"]]
        errors += [f"ongoing_shown item {e!r}/{w!r} is not an ongoing item"
                   for e, w in shown if (e, w) not in known]
        if len(set(shown)) != len(shown):
            errors.append("ongoing_shown lists an item twice")
        if len(shown) > limits.ongoing_shown:
            errors.append(f"ongoing_shown has more than {limits.ongoing_shown} items")
        return errors

    # The state of this tick is still in memory: the context shows it, not the file.
    context = chron.context(world)
    context["state"] = {k: v for k, v in asdict(state).items() if k != "paused"}
    payload = {"context": context,
               "period": {"start": str(ts.period.start), "end": str(ts.period.end)},
               "reports": _report_items(world, ts.tick),
               "verdict_notes": (ts.verdict or {}).get("notes") or "",
               "texture_pool": state.texture_pool, "ongoing": ongoing}
    data = chron.ask(app.env, "end_of_tick", payload, _TICK_SCHEMA, check=check)
    state.last_tick_digest = data["digest"]
    state.open_threads = data["open_threads"]
    state.texture_pool += [{"id": f"tx-T{ts.tick}-{n}", "text": line, "added_tick": ts.tick}
                           for n, line in enumerate(data["texture"], 1)]
    state.use_texture(data["used_texture"])
    state.age_texture(ts.tick, limits)
    shown = ongoing if len(ongoing) <= limits.ongoing_shown else data["ongoing_shown"]
    state.ongoing_shown = [{"entity": i["entity"], "what": i["what"]} for i in shown]


_FOLLOWUPS_SCHEMA = {
    "type": "object", "required": ["apply_now", "reason"], "additionalProperties": False,
    "properties": {"apply_now": _IDS, "reason": _STR}}


def choose_followups(app: App, ts: TickState, ctx: CallContext, items: list[InboxItem]) -> list[str]:
    """The ids of the requests, among `items`, that must be applied before the tick ends."""
    world, offered = app.main_world, {i.id for i in items}

    def check(data: dict) -> list[str]:
        ids = data["apply_now"]
        errors = [f"apply_now id {i!r} is not one of the offered requests" for i in ids if i not in offered]
        errors += [f"apply_now lists {i!r} twice" for i in sorted(set(ids)) if ids.count(i) > 1]
        return errors

    payload = {"context": chron.context(world),
               "period": {"start": str(ts.period.start), "end": str(ts.period.end)},
               "requests": [{"id": i.id, "from": i.from_, "to": i.to, "about": i.about,
                             "when": i.when, "text": i.text} for i in items],
               "headlines": [{"role": r.role, "headline": r.headline}
                             for r in reports_of_tick(world, ts.tick)],
               "limit": app.cfg.limits.followups_per_tick}
    return chron.ask(app.env, "followups", payload, _FOLLOWUPS_SCHEMA, check=check)["apply_now"]


def _entry_path(world: Path, prompt: int, date: str | None = None) -> Path | None:
    if date is not None:
        return world / "chronicle" / f"P-{prompt:04d}-{date}.md"
    return next(iter(sorted((world / "chronicle").glob(f"P-{prompt:04d}-*.md"))), None)


def end_of_step(app: App, step: StepState) -> None:
    world = app.main_world
    state = load_state(world)
    index = build_index(world)
    valid = set(index.active) | set(index.tombstones) | canon_ids(world)

    def check(data: dict) -> list[str]:
        return [f"facts_used id {i!r} does not resolve" for i in data["facts_used"] if i not in valid]

    rec = (read_recent(world, step.tick + 1, 1) or [{}])[0] if step.tick is not None else {}
    payload = {"context": chron.context(world), "span": step.span,
               "tick": {"tick": step.tick, "period": rec.get("period"),
                        "digest": state.last_tick_digest},
               "reports": _report_items(world, step.tick) if step.tick is not None else [],
               "texture_pool": state.texture_pool, "narration": state.narration}
    data = chron.ask(app.env, "chronicle", payload, _CHRONICLE_SCHEMA, check=check,
                     guideline=chron.guideline(app.env))
    front = {"prompts": step.prompts, "tick": step.tick, "title": data["title"],
             "facts_used": data["facts_used"]}
    narrative = data["narrative"].rstrip("\n") + "\n"
    write_text(_entry_path(world, step.prompts[-1], state.date),
               "---\n" + dump_yaml(front) + "---\n" + narrative)


def chronicle_text(world: Path, prompt: int) -> str | None:
    path = _entry_path(Path(world), prompt)
    if path is None:
        return None
    text = read_text(path)
    end = text.find("\n---\n", 3) if text.startswith("---\n") else -1
    return text[end + 5:] if end >= 0 else text


def wire(app: App) -> None:
    app.followups = partial(choose_followups, app)
    app.end_of_tick = partial(end_of_tick, app)
    app.end_of_step = partial(end_of_step, app)
