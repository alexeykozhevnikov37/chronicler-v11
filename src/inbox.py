"""inbox.yaml: requests between agents (§7.6) and the requests a second call may serve (§10.3)."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from chronicler.config import Limits
from chronicler.roles import DOMAIN_ROLES, ROLES
from chronicler.textio import dump_yaml, load_yaml, read_text, write_text

KINDS = ("effect", "due", "unlink", "violation")
RESULTS = ("done", "rejected")


@dataclass
class InboxItem:
    id: str
    from_: str
    to: str
    kind: str
    about: list[str]
    when: str
    source: str
    text: str
    created_tick: int
    status: str = "pending"
    note: str = ""


@dataclass
class Inbox:
    items: list[InboxItem] = field(default_factory=list)

    def add(self, tick: int, from_: str, to: str, kind: str, about: list[str],
            when: str, source: str, text: str) -> InboxItem:
        if kind not in KINDS:
            raise ValueError(f"unknown inbox kind: {kind}")
        if to not in ROLES:
            raise ValueError(f"unknown target role: {to}")
        if kind == "effect":
            if from_ not in ROLES:
                raise ValueError(f"unknown source role: {from_}")
            if to == "continuity" or ROLES.index(to) >= ROLES.index(from_):
                raise ValueError(f"{from_} cannot send a request to {to}")
        elif kind == "violation":
            if from_ != "continuity" or to not in DOMAIN_ROLES:
                raise ValueError("a violation goes from continuity to a domain role")
        elif from_ not in ROLES and from_ not in ("schedule", "archive"):
            raise ValueError(f"unknown source: {from_}")
        prefix = f"req-T{tick}-"
        used = [int(i.id[len(prefix):]) for i in self.items
                if i.id.startswith(prefix) and i.id[len(prefix):].isdigit()]
        item = InboxItem(f"{prefix}{max(used, default=0) + 1}", from_, to, kind, list(about),
                         when, source, text, tick)
        self.items.append(item)
        return item

    def pending_for(self, role: str) -> list[InboxItem]:
        return [i for i in self.items if i.status == "pending" and i.to == role]

    def answer(self, id: str, result: str, note: str) -> None:
        if result not in RESULTS:
            raise ValueError(f"result must be done or rejected: {result}")
        for i in self.items:
            if i.id == id:
                i.status, i.note = result, note
                return
        raise KeyError(id)

    def raised_in(self, tick: int, ran: list[str]) -> list[InboxItem]:
        """Pending requests of kind `effect` created in `tick` whose target has already run."""
        return [i for i in self.items if i.status == "pending" and i.kind == "effect"
                and i.created_tick == tick and i.to in ran]

    def overdue(self, tick: int, limits: Limits) -> list[InboxItem]:
        return [i for i in self.items
                if i.status == "pending" and tick - i.created_tick >= limits.request_ticks]


def load_inbox(world: Path) -> Inbox:
    path = Path(world) / "inbox.yaml"
    data = load_yaml(read_text(path)) or [] if path.is_file() else []
    return Inbox([
        InboxItem(
            id=str(d["id"]), from_=str(d["from"]), to=str(d["to"]), kind=str(d["kind"]),
            about=list(d.get("about") or []), when=str(d.get("when", "")),
            source=str(d.get("source", "")),
            text=str(d.get("text", "")), created_tick=int(d["created_tick"]),
            status=str(d.get("status", "pending")), note=str(d.get("note", "")),
        ) for d in data
    ])


def save_inbox(world: Path, inbox: Inbox) -> None:
    rows = [{
        "id": i.id, "from": i.from_, "to": i.to, "kind": i.kind, "about": i.about,
        "when": i.when, "source": i.source, "text": i.text,
        "created_tick": i.created_tick,
    } for i in inbox.items if i.status == "pending"]
    write_text(Path(world) / "inbox.yaml", dump_yaml(rows))
