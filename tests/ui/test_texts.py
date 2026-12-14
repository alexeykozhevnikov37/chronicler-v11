import pytest

from src.calendar import Span
from src.ui.texts import header_text, span_words, waiting_text


@pytest.mark.parametrize("span,words", [(Span(23), "23 years"), (Span(0, 6), "6 months"), (Span(1), "1 year"),
                                        (Span(29, 2, 3), "29 years, 2 months and 3 days"), (Span(0, 1, 1), "1 month and 1 day")])
def test_span_words(span, words):
    assert span_words(span) == words


def test_header():
    assert header_text(None) == "Choosing time span duration"
    assert header_text(Span(23)) == "Generating the chronicle for next 23 years"


def _tool(tool, *paths):
    return {"kind": "tool", "tool": tool, "paths": list(paths)}


def _call(call):
    return {"kind": "call", "call": call}


def _phase(phase):
    return {"kind": "phase", "phase": phase}


@pytest.mark.parametrize("event, action, text", [
    (_call("intake"), "intervene", "The Chronicler weighs your words..."),
    (_call("span"), "observe", "The Chronicler measures the time ahead..."),
    (_call("step"), "observe", "The Chronicler watches the world turn..."),
    (_tool("read_files"), "intervene", "The Chronicler watches the world turn..."),
    (_tool("list_files"), "observe", "The Chronicler watches the world turn..."),
    (_tool("history_find"), "observe", "The Chronicler consults the histories..."),
    (_tool("history_read"), "explore", "The Chronicler consults the histories..."),
    (_tool("history_add"), "observe", "The Chronicler commits the past to the histories..."),
    (_tool("replace_in_files", "current.md", "knowledge/lands.md"), "observe",
     "The Chronicler revises what is known of the world..."),
    (_tool("delete_files", "knowledge/lands.md"), "explore", "The Chronicler revises what is known of the world..."),
    (_tool("write_files", "current.md"), "observe", "The Chronicler records the present..."),
    (_tool("write_files"), "observe", "The Chronicler thinks..."),
    (_tool("read_files"), "explore", "The Chronicler ponders over your question..."),
    (_call("explore"), "explore", "The Chronicler ponders over your question..."),
    (_phase("saving"), "observe", "The Chronicler sets down the chronicle..."),
    (_phase("saving"), "intervene", "The Chronicler sets down the chronicle..."),
    (_phase("saving"), "explore", "The Chronicler thinks..."),
    (_phase("answered"), "observe", "The Chronicler weighs your answer..."),
    (_phase("lint"), "observe", "The Chronicler thinks..."),
    (_tool("ask_user"), "observe", "The Chronicler thinks..."),
    (None, "undo", "The time turns back..."),
    (None, "observe", "The Chronicler thinks..."),
    (None, "genesis", "Imagining the world..."),
    (_call("genesis-sheet"), "genesis", "Imagining the world..."),
    (_call("genesis-world"), "genesis", "The world is being created"),
    (_tool("read_files"), "genesis", "The world is being created"),
    (_tool("history_read"), "genesis", "The world is being created"),
    (_tool("write_files", "knowledge/lands.md"), "genesis", "Writing what is known of the world..."),
    (_tool("write_files", "current.md"), "genesis", "Writing the present day..."),
    (_tool("history_add"), "genesis", "Writing the history of the world..."),
    (_phase("saving"), "genesis", "The world is being created"),
    (_phase("lint"), "genesis", "Adding finishing touches to the world")])
def test_waiting_text(event, action, text):
    assert waiting_text(event, action) == text
