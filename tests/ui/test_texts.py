import pytest

from chronicler.calendar import Span
from chronicler.ui.texts import header_text, span_words, waiting_text


@pytest.mark.parametrize("span,words", [(Span(23), "23 years"), (Span(0, 6), "6 months"), (Span(1), "1 year"),
                                        (Span(29, 2, 3), "29 years, 2 months and 3 days"), (Span(0, 1, 1), "1 month and 1 day")])
def test_span_words(span, words):
    assert span_words(span) == words


def test_waiting_and_header():
    assert waiting_text({"kind": "agent", "role": "conflict"}, "normal") == "The Chronicler thinks about war..."
    assert waiting_text({"kind": "agent", "role": "continuity"}, "normal") == \
        "The Chronicler thinks about consistency..."
    assert waiting_text({"kind": "chronicler", "call": "intake"}, "normal") == "The Chronicler thinks about philosophy..."
    assert waiting_text(None, "normal") == "The Chronicler thinks about philosophy..."
    assert waiting_text({"kind": "agent", "role": "economy"}, "fate") == "The Chronicler thinks about Fate"
    assert header_text(None) == "Choosing time span duration"
    assert header_text(Span(23)) == "Generating the chronicle for next 23 years"


def test_explore_waiting_text():
    from chronicler.ui.texts import EXPLORE_WAITING
    assert EXPLORE_WAITING == "The Chronicler ponders over your question..."
    assert waiting_text({"kind": "chronicler", "call": "explore_route"}, "normal", "explore") == EXPLORE_WAITING
    assert waiting_text(None, "normal", "explore") == EXPLORE_WAITING
    assert waiting_text({"kind": "agent", "role": "culture"}, "normal", "explore") ==         "The Chronicler thinks about culture..."
    assert waiting_text(None, "normal", "observe") == "The Chronicler thinks about future..."
    assert waiting_text({"kind": "agent", "role": "economy"}, "fate", "explore") == "The Chronicler thinks about Fate"


def test_action_waiting_texts():
    call = {"kind": "chronicler", "call": "end_of_tick"}
    assert waiting_text(call, "normal", "intervene") == "The Chronicler thinks about future..."
    assert waiting_text(call, "normal", "answer") == "The Chronicler answers your question..."
    assert waiting_text(None, "normal", "undo") == "The time turns back..."
    assert waiting_text(None, "normal") == "The Chronicler thinks about philosophy..."
    assert waiting_text({"kind": "agent", "role": "economy"}, "fate", "answer") == "The Chronicler thinks about Fate"


def test_genesis_waiting_texts():
    def text(event):
        return waiting_text(event, "normal", "genesis")
    assert text(None) == "Imagining the world..."
    assert text({"kind": "chronicler", "call": "genesis-turn"}) == "Imagining the world..."
    assert text({"kind": "chronicler", "call": "genesis-world"}) == "The world is being created"
    assert text({"kind": "agent", "role": "culture", "mode": "genesis"}) == "Culture & Religion is being created"
    assert text({"kind": "agent", "role": "arcana", "mode": "genesis"}) == "Arcana is being created"
    assert text({"kind": "chronicler", "call": "genesis-general-canon"}) == "Establishing core facts"
    assert text({"kind": "chronicler", "call": "genesis-fix"}) == "Adding finishing touches to the world"
    assert text({"kind": "agent", "role": "continuity", "mode": "audit"}) == "The Chronicler thinks about consistency..."
