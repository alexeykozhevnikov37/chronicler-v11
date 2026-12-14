import copy
import json
import re
from types import SimpleNamespace

from chronicler.entity import dump_entity, parse_entity
from chronicler.roles import DOMAIN_ROLES, owner_of
from chronicler.textio import load_yaml


def text(s):
    return SimpleNamespace(type="text", text=s)


def tool(name, input, id):
    return SimpleNamespace(type="tool_use", id=id, name=name, input=input)


def response(*blocks, stop="end_turn", usage=None):
    if usage is None:
        usage = SimpleNamespace(input_tokens=0, output_tokens=0,
                                cache_read_input_tokens=0, cache_creation_input_tokens=0)
    return SimpleNamespace(content=list(blocks), stop_reason=stop, usage=usage)


class _FakeStream:
    """What `client.messages.stream(...)` returns: a context manager with `get_final_message()`."""

    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


class FakeClient:
    """`responder` is a list of responses served in order, or a callable kwargs -> response."""

    def __init__(self, responder):
        self.responder = responder
        self.calls = []
        self._next = 0
        self.messages = SimpleNamespace(stream=self._stream)

    def _stream(self, **kwargs):
        self.calls.append(copy.deepcopy(kwargs))
        if callable(self.responder):
            r = self.responder(kwargs)
        else:
            r = self.responder[self._next]
            self._next += 1
        return _FakeStream(r)


DEFAULT_END = "110-01-01"
_ROLE = re.compile(r"ROLE=(\w+)")
_KIND = re.compile(r"KIND=([\w-]+)")
_FILE = re.compile(r"^=== (.*) ===\n", re.MULTILINE)
_FENCE = re.compile(r"```yaml\n(.*?)```", re.DOTALL)


def parse_minimal(rendered: str) -> dict[str, str]:
    """Inverse of `render_minimal`."""
    parts = _FILE.split(rendered)
    return {parts[i]: ("" if parts[i + 1].strip() == "(empty)" else parts[i + 1])
            for i in range(1, len(parts) - 1, 2)}


def brief_of(kwargs) -> dict:
    m = _FENCE.search(kwargs["messages"][0]["content"])
    return (load_yaml(m.group(1)) if m else None) or {}


def scripted_agent(script):
    """A responder for FakeClient. `script[role](files, kwargs)` returns every response of one call."""
    def respond(kwargs):
        system = kwargs["system"][0]["text"]
        messages = kwargs["messages"]
        if _ROLE.search(system).group(1) == "chronicler":
            kind = _KIND.search(system).group(1)
            k = sum(1 for m in messages if m["role"] == "assistant")
            return script[f"chronicler:{kind}"](kwargs)[k]
        role = role_of(kwargs)
        files = parse_minimal("".join(b["text"] for b in kwargs["system"][1:])
                              + messages[2]["content"][0]["content"])
        k = sum(1 for m in messages if m["role"] == "assistant") - 1
        return script[role](files, kwargs)[k]
    return respond


def bump_as_of(files, paths, end):
    entries = []
    for p in paths:
        e = parse_entity(files[p], p)
        e.as_of = end
        entries.append({"path": p, "content": dump_entity(e)})
    return [tool("write_files", {"files": entries}, "w0")]


def report_text(**fields) -> str:
    data = {"headline": "Quiet.", "report": "Nothing of note.", "entities": [],
            "inbox_done": [], "inbox_out": [], "schedule": [],
            "shared_proposals": [], "inquiries": [], "log": ""}
    data.update(fields)
    return json.dumps(data)


def observations_entry(role: str, end: str, lines: list[str] = ()) -> dict:
    """The `{"path", "content"}` entry of a role's observations file, dated `end`, for a `write_files` batch."""
    from chronicler.observations import path_of, render_observations
    return {"path": path_of(role), "content": render_observations(end, list(lines) or ["Figures are steady."])}


def quiet_with(**fields):
    def script(files, kwargs):
        brief = brief_of(kwargs)
        role = _ROLE.search(kwargs["system"][0]["text"]).group(1)
        own = [i["path"] for i in (brief.get("dossier") or {}).get("own", [])]
        if not own:
            own = [p for p in files if owner_of(p) == role]
        end = (brief.get("period") or {}).get("to") or brief.get("date") or DEFAULT_END
        done = text(report_text(**fields))
        entries = [{"path": p, "content": dump_entity(_bumped(files, p, end))} for p in own]
        if brief.get("mode") == "tick" and "revision" not in brief:
            entries.append(observations_entry(brief.get("role") or role, end))
        if not entries:
            return [response(done)]
        return [response(tool("write_files", {"files": entries}, "w0"), stop="tool_use"), response(done)]
    return script


def _bumped(files, path, end):
    e = parse_entity(files[path], path)
    e.as_of = end
    return e


def role_of(kwargs) -> str:
    role = _ROLE.search(kwargs["system"][0]["text"]).group(1)
    if role == "domain":  # the explore prompt is shared by the seven domain roles: the brief names the role
        role = brief_of(kwargs)["role"]
    return role


def is_first_turn(kwargs) -> bool:
    return sum(1 for m in kwargs["messages"] if m["role"] == "assistant") == 1


def first_user_text(client, role: str, tick: int = 1) -> str:
    firsts = [c for c in client.calls if is_first_turn(c) and role_of(c) == role]
    return firsts[tick - 1]["messages"][0]["content"]


def first_brief(client, role: str, tick: int = 1) -> dict:
    firsts = [c for c in client.calls if is_first_turn(c) and role_of(c) == role]
    return brief_of(firsts[tick - 1])


def verdict_text(**fields) -> str:
    data = {"mode": "audit", "result": "pass", "violations": [], "mandatory": [], "proposals": [],
            "revivals": [], "canon_changes": [], "inquiries": [], "pending": [],
            "preflight": {"status": "none", "conflicts": []}, "notes": ""}
    data.update(fields)
    if "violations" in fields and "result" not in fields:
        data["result"] = "fail"
    return json.dumps(data)


def continuity_with(audit=None, preflight=None, writes=None):
    def script(files, kwargs):
        if brief_of(kwargs).get("mode") == "preflight":
            return [response(text(verdict_text(
                mode="preflight", preflight=preflight or {"status": "accepted", "conflicts": []})))]
        ids = [m["id"] for m in brief_of(kwargs).get("mandatory") or []]
        done = text(verdict_text(**{"mandatory": [{"id": i, "reflected": True} for i in ids],
                                    **(audit or {})}))
        if not writes:
            return [response(done)]
        return [response(tool("write_files", {"files": [{"path": p, "content": c} for p, c in writes]}, "w0"),
                         stop="tool_use"), response(done)]
    return script


def quiet_all() -> dict:
    from chronicler.roles import DOMAIN_ROLES
    return {**{r: quiet_with() for r in DOMAIN_ROLES}, "continuity": continuity_with()}


def revision_refuses(script):
    """Behaves like `script`, except that a revision call (brief has `revision`) is refused."""
    def wrapped(files, kwargs):
        if "revision" in brief_of(kwargs):
            return [response(stop="refusal")]
        return script(files, kwargs)
    return wrapped


def fail_first(script):
    """Refuses the first call of its role, then behaves like `script`."""
    seen = []

    def wrapped(files, kwargs):
        if not seen:
            seen.append(1)
            return [response(stop="refusal")]
        return script(files, kwargs)
    return wrapped


def chron_json(obj):
    return response(text(json.dumps(obj)))


def chron_defaults() -> dict:
    """A quiet answer for every kind of Chronicler call, as a `scripted_agent` script."""
    answers = {
        "intake": {"decree": None, "note": None},
        "span": {"years": 1, "months": 0, "days": 0, "reason": "quiet times"},
        "inquiry_block": {"brief": "Something stirs. What happens?", "definitions": ["It passes.", "It grows."],
                          "does_not_happen": "Nothing comes of it."},
        "confirm_block": {"brief": "Which reading do you mean?", "versions": ["The strict one.", "The loose one."],
                          "withdraw": "Withdraw the decree."},
        "followups": {"apply_now": [], "reason": ""},
        "end_of_tick": {"digest": "", "open_threads": "", "texture": [], "used_texture": [],
                        "ongoing_shown": []},
        "chronicle": {"title": "", "narrative": "", "facts_used": []},
        "explore_route": {"path": "future", "question": "", "owners": [], "answer": "Only the passing of time will tell."},
        "explore_answer": {"answer": ""},
        "genesis-turn": {"questions": []},
        "genesis-fix": {"files": []},
    }
    for kind in ("world", "environment", "arcana", "population", "economy", "culture", "factions",
                 "conflict", "general-canon"):
        answers[f"genesis-{kind}"] = {"files": []}
    return {f"chronicler:{k}": (lambda kw, a=a: [chron_json(a)]) for k, a in answers.items()}


def payload_of(kwargs) -> dict:
    content = kwargs["messages"][0]["content"]
    if isinstance(content, list):
        content = content[0]["text"]
    m = _FENCE.search(content)
    return (load_yaml(m.group(1)) if m else None) or {}


QUESTION = {"question": "Who rules the highlands?", "boundary": "b-1"}


def raise_once(role):
    """`role` reports one inquiry on its first tick call and is quiet after."""
    calls = []   # the variant chosen by the first turn of each call, kept for its later turns

    def script(files, kwargs):
        if is_first_turn(kwargs):
            calls.append("raise" if "raise" not in calls else "quiet")
        fields = {"inquiries": [QUESTION]} if calls[-1] == "raise" else {}
        return quiet_with(**fields)(files, kwargs)
    return script


def kind_of(kwargs) -> str:
    m = _KIND.search(kwargs["system"][0]["text"])
    return m.group(1) if m else None


def DECREE(text, kind, until=None, about=()):
    return {"text": text, "kind": kind, "until": until, "about": list(about)}


def intakes(*decrees, note=None):
    """A Chronicler intake script: the decrees in turn, one per call; the note only on a call that is not
    decree-only."""
    calls = []

    def script(kwargs):
        if not any(m["role"] == "assistant" for m in kwargs["messages"]):
            calls.append(1)
        d = decrees[min(len(calls), len(decrees)) - 1] if decrees else None
        ds = [d] if d else []
        ns = [{"text": note, "replaces": None}] if note and not payload_of(kwargs)["decree_only"] else []
        return [chron_json({"decrees": ds, "notes": ns})]
    return script


def preflights(*statuses, notes="", conflicts=()):
    """A Continuity script: the preflight statuses in turn (the last repeats), quiet audits."""
    seen = []

    def script(files, kwargs):
        if brief_of(kwargs).get("mode") != "preflight":
            return continuity_with()(files, kwargs)
        seen.append(1)
        status = statuses[min(len(seen), len(statuses)) - 1]
        return [response(text(verdict_text(mode="preflight", notes=notes,
                                           preflight={"status": status, "conflicts": list(conflicts)})))]
    return script


class Asker:
    """Answers the choice blocks with the given choices in order and records what it was shown."""

    def __init__(self, *choices, raise_=None):
        self.choices = list(choices)
        self.raise_ = raise_
        self.shown = []

    def __call__(self, block):
        from chronicler.blocks import ChoiceBlock
        self.shown.append(ChoiceBlock.from_dict(block.to_dict()))
        if self.raise_ is not None:
            raise self.raise_
        return self.choices.pop(0)


def narrating(text):
    """`chron_defaults()` with a chronicle answer of `text`."""
    return {**chron_defaults(),
            "chronicler:chronicle": lambda kw: [chron_json({"title": "T", "narrative": text, "facts_used": []})]}
