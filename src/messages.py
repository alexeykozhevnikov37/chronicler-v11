"""The message log of the Chronicle panel (v10 §17.4): JSON lines in .git/chronicler/messages.jsonl."""
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from chronicler.textio import read_text

ABANDONED = "Abandoned when the Chronicler was closed."


@dataclass
class Part:
    type: str  # text, note, narrative, error, failure, block, question
    prompt: int | None = None
    text: str = ""
    block: dict | None = None  # a ChoiceBlock.to_dict()
    chosen: dict | None = None  # {"option", "text", "prompt"}
    reply: str | None = None  # the answer to a question part


@dataclass
class Message:
    id: int
    kind: str  # genesis, observe, intervene, explore
    text: str
    prompts: list[int] = field(default_factory=list)
    after: int | None = None  # the highest live prompt when it started
    state: str = "running"  # running, done, failed, paused, abandoned
    parts: list[Part] = field(default_factory=list)
    debug: list[dict] = field(default_factory=list)


def _message_from_dict(d: dict) -> Message:
    d = dict(d)
    d["parts"] = [Part(**p) for p in d.get("parts", [])]
    return Message(**d)


class MessageLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.items: list[Message] = []
        if self.path.exists():
            for line in read_text(self.path).split("\n"):
                if line.strip():
                    self.items.append(_message_from_dict(json.loads(line)))

    def save(self) -> None:
        text = "".join(json.dumps(asdict(m), ensure_ascii=False) + "\n" for m in self.items)
        data = text.encode("utf-8")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_bytes(data)
        os.replace(tmp, self.path)

    def add(self, kind: str, text: str, after: int | None) -> Message:
        message = Message(id=max((m.id for m in self.items), default=0) + 1,
                          kind=kind, text=text, after=after)
        self.items.append(message)
        self.save()
        return message

    def remove(self, message: Message) -> None:
        self.items.remove(message)
        self.save()

    def last(self) -> Message | None:
        return self.items[-1] if self.items else None

    def prune(self, live: list[int]) -> None:
        alive = set(live)
        for index, m in enumerate(self.items):
            if m.prompts:
                gone = m.prompts[0] not in alive
            else:
                # A promptless message with after=None ran before any prompt existed:
                # there is nothing it could belong to, so it is kept.
                gone = m.after is not None and m.after not in alive
            if gone:
                del self.items[index:]
                break
        for m in self.items:
            m.prompts = [p for p in m.prompts if p in alive]
            m.parts = [p for p in m.parts if p.prompt is None or p.prompt in alive]
            for part in m.parts:
                if part.chosen is not None and part.chosen.get("prompt") not in alive:
                    part.chosen = None
            # Only Inquiry blocks survive a restart (§17.7); others wait on a live worker.
            if m.state != "running" and any(
                    p.type == "block" and p.chosen is None and (p.block or {}).get("kind") == "inquiry"
                    for p in m.parts):
                m.state = "paused"
        self.save()

    def abandon_running(self) -> None:
        for m in self.items:
            if m.state == "running":
                m.state = "abandoned"
                m.parts = [Part("failure", None, ABANDONED)]
        self.save()
