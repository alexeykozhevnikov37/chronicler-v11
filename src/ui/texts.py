"""The texts the desktop app shows (v10 §17.3)."""
from chronicler.actions import span_words
from chronicler.calendar import Span

__all__ = ["ERROR_STYLE", "EXPLORE_WAITING", "WAITING", "span_words", "waiting_text", "header_text"]

ERROR_STYLE = "color: red;"
DEFAULT_WAITING = "The Chronicler thinks about philosophy..."
FATE_WAITING = "The Chronicler thinks about Fate"
EXPLORE_WAITING = "The Chronicler ponders over your question..."
FUTURE_WAITING = "The Chronicler thinks about future..."
UNDO_WAITING = "The time turns back..."
ANSWER_WAITING = "The Chronicler answers your question..."
GENESIS_WAITING = "Imagining the world..."
GENESIS_WORLD_WAITING = "The world is being created"
GENESIS_FINISHING_WAITING = "Adding finishing touches to the world"
GENESIS_CANON_WAITING = "Establishing core facts"

WAITING = {
    "environment": "The Chronicler thinks about nature...",
    "arcana": "The Chronicler thinks about magic...",
    "population": "The Chronicler thinks about population...",
    "economy": "The Chronicler thinks about economy...",
    "culture": "The Chronicler thinks about culture...",
    "factions": "The Chronicler thinks about politics...",
    "conflict": "The Chronicler thinks about war...",
    "continuity": "The Chronicler thinks about consistency...",
    "chronicler": DEFAULT_WAITING,
    "default": DEFAULT_WAITING,
}

# The text of a Chronicler call (not an agent call), by the kind of the running action.
ACTION_WAITING = {
    "observe": FUTURE_WAITING,
    "intervene": FUTURE_WAITING,
    "explore": EXPLORE_WAITING,
    "answer": ANSWER_WAITING,
    "undo": UNDO_WAITING,
    "genesis": GENESIS_WAITING,
}

GENESIS_CALL_WAITING = {
    "genesis-world": GENESIS_WORLD_WAITING,
    "genesis-general-canon": GENESIS_CANON_WAITING,
    "genesis-fix": GENESIS_FINISHING_WAITING,
}

GENESIS_DOMAIN_NAMES = {
    "environment": "Environment", "arcana": "Arcana", "population": "Population", "economy": "Economy",
    "culture": "Culture & Religion", "factions": "Factions", "conflict": "Conflict",
}


def waiting_text(event: dict | None, phase: str, action: str = "") -> str:
    """What the Chronicler is shown to think about; `action` is the kind of the running action."""
    if phase == "fate":
        return FATE_WAITING
    kind = event.get("kind") if event else None
    if kind == "agent":
        role = event.get("role", "")
        if event.get("mode") == "genesis" and role in GENESIS_DOMAIN_NAMES:
            return f"{GENESIS_DOMAIN_NAMES[role]} is being created"
        return WAITING.get(role, DEFAULT_WAITING)
    if kind == "chronicler" and action == "genesis":
        return GENESIS_CALL_WAITING.get(event.get("call", ""), GENESIS_WAITING)
    return ACTION_WAITING.get(action, DEFAULT_WAITING)


def header_text(span: Span | None) -> str:
    if span is None:
        return "Choosing time span duration"
    return f"Generating the chronicle for next {span_words(span)}"
