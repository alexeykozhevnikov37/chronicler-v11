"""The texts the desktop app shows (§13.3)."""
from src import current, knowledge
from src.actions import span_words
from src.calendar import Span

__all__ = ["ERROR_STYLE", "span_words", "waiting_text", "header_text"]

ERROR_STYLE = "color: red;"
DEFAULT_WAITING = "The Chronicler thinks..."
INTAKE_WAITING = "The Chronicler weighs your words..."
SPAN_WAITING = "The Chronicler measures the time ahead..."
STEP_WAITING = "The Chronicler watches the world turn..."
CONSULT_WAITING = "The Chronicler consults the histories..."
PAST_WAITING = "The Chronicler commits the past to the histories..."
KNOWLEDGE_WAITING = "The Chronicler revises what is known of the world..."
PRESENT_WAITING = "The Chronicler records the present..."
ANSWERED_WAITING = "The Chronicler weighs your answer..."
SAVING_WAITING = "The Chronicler sets down the chronicle..."
EXPLORE_WAITING = "The Chronicler ponders over your question..."
UNDO_WAITING = "The time turns back..."
GENESIS_WAITING = "Imagining the world..."
GENESIS_WORLD_WAITING = "The world is being created"
GENESIS_KNOWLEDGE_WAITING = "Writing what is known of the world..."
GENESIS_PRESENT_WAITING = "Writing the present day..."
GENESIS_PAST_WAITING = "Writing the history of the world..."
GENESIS_FINISHING_WAITING = "Adding finishing touches to the world"

_CALL_WAITING = {
    "intake": INTAKE_WAITING,
    "span": SPAN_WAITING,
    "step": STEP_WAITING,
    "explore": EXPLORE_WAITING,
    "genesis-sheet": GENESIS_WAITING,
    "genesis-world": GENESIS_WORLD_WAITING,
}
# While the model reads its files, by the kind of the running action.
_READ_WAITING = {
    "observe": STEP_WAITING,
    "intervene": STEP_WAITING,
    "explore": EXPLORE_WAITING,
    "genesis": GENESIS_WORLD_WAITING,
}
_READ_TOOLS = ("read_files", "list_files")
_HISTORY_TOOLS = ("history_find", "history_read")
_WRITE_TOOLS = ("write_files", "replace_in_files", "delete_files")
_STEP_ACTIONS = ("observe", "intervene")


def _tool_text(event: dict, action: str) -> str:
    tool = event.get("tool")
    genesis = action == "genesis"
    if tool in _READ_TOOLS:
        return _READ_WAITING.get(action, DEFAULT_WAITING)
    if tool in _HISTORY_TOOLS:
        return GENESIS_WORLD_WAITING if genesis else CONSULT_WAITING
    if tool == "history_add":
        return GENESIS_PAST_WAITING if genesis else PAST_WAITING
    if tool in _WRITE_TOOLS:
        paths = event.get("paths") or []
        if any(p.startswith(knowledge.DIR + "/") for p in paths):
            return GENESIS_KNOWLEDGE_WAITING if genesis else KNOWLEDGE_WAITING
        if paths and all(p == current.PATH for p in paths):
            return GENESIS_PRESENT_WAITING if genesis else PRESENT_WAITING
    return GENESIS_WORLD_WAITING if genesis else DEFAULT_WAITING


def waiting_text(event: dict | None, action: str) -> str:
    """What the Chronicler is doing: `action` is the kind of the running action, `event` the last progress event
    of kind `call`, `tool` or `phase`."""
    if action == "undo":
        return UNDO_WAITING
    kind = event.get("kind") if event else None
    if kind == "call":
        return _CALL_WAITING.get(event.get("call"), DEFAULT_WAITING)
    if kind == "tool":
        return _tool_text(event, action)
    if kind == "phase":
        phase = event.get("phase")
        if action == "genesis":
            return GENESIS_FINISHING_WAITING if phase == "lint" else GENESIS_WORLD_WAITING
        if phase == "answered":
            return ANSWERED_WAITING
        if phase == "saving" and action in _STEP_ACTIONS:
            return SAVING_WAITING
    return GENESIS_WAITING if action == "genesis" else DEFAULT_WAITING


def header_text(span: Span | None) -> str:
    if span is None:
        return "Choosing time span duration"
    return f"Generating the chronicle for next {span_words(span)}"
