"""A stand-in for WorldSession with canned messages; records every call."""
import threading

from chronicler.messages import Message, Part
from chronicler.session import Status, UndoNotice


class FakeLog:
    def __init__(self, items: list[Message]):
        self.items = items

    def last(self) -> Message | None:
        return self.items[-1] if self.items else None


class FakeSession:
    def __init__(self, name: str = "Testia"):
        self.name = name
        self.calls: list[tuple] = []
        self.closed = False
        self.units = "SI"
        self.tone = ("all-round", "")
        self.span_error: str | None = None
        self.intervene_result = None   # a Rejected, to be returned instead of a message
        self.progress = lambda event: None   # the tests wire it to the runner
        self.block: threading.Event | None = None   # when set, observe waits on it
        self.messages = FakeLog([self._message(1, "genesis", name, "The world begins."),
                                 self._message(2, "observe", "Observe: 3 years", "Three years pass."),
                                 self._message(3, "explore", "Who rules Karth?", "A king.")])
        self.status_value = Status(f"{name} Year 100", ["Karth: raids"], False, True, False)

    @staticmethod
    def _message(id: int, kind: str, text: str, reply: str) -> Message:
        return Message(id=id, kind=kind, text=text, state="done", parts=[Part("narrative", id, reply)])

    def _add(self, kind: str, text: str) -> Message:
        m = self._message(len(self.messages.items) + 1, kind, text, f"Reply to {text}")
        self.messages.items.append(m)
        return m

    def status(self) -> Status:
        return self.status_value

    def check_span(self, span):
        return self.span_error

    def observe(self, span):
        self.calls.append(("observe", span))
        m = self._add("observe", "Observe")
        m.state = "running"
        self.progress({"kind": "message", "id": m.id})
        if self.block is not None:
            self.block.wait(10)
        m.state = "done"
        return m

    def intervene(self, text, span, ask):
        self.calls.append(("intervene", text, span))
        if self.intervene_result is not None:
            return self.intervene_result
        return self._add("intervene", text)

    def explore(self, text, ask_question):
        self.calls.append(("explore", text))
        return self._add("explore", text)

    def answer_inquiry(self, choice):
        self.calls.append(("answer_inquiry", choice))
        return self._add("observe", "answer")

    def undo(self) -> UndoNotice:
        self.calls.append(("undo",))
        return UndoNotice("Undone.")

    def set_units(self, units: str) -> None:
        self.units = units
        self.calls.append(("set_units", units))

    def set_tone(self, tone: str, note: str = "") -> None:
        self.tone = (tone, note)
        self.calls.append(("set_tone", tone, note))

    def stop(self) -> None:
        self.calls.append(("stop",))

    def close(self) -> None:
        self.closed = True
        self.calls.append(("close",))
