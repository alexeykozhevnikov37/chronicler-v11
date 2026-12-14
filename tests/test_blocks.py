import pytest

from chronicler.blocks import (Choice, ChoiceBlock, cap_block, check_block, choice_error, confirm_block,
                               inquiry_block, match_decree)
from chronicler.canon import CanonLine
from chronicler.config import Limits
from chronicler.decree import Decree
from chronicler.verdict import Verdict
from tests.fakes import FakeClient, chron_json, payload_of, scripted_agent

LIM = Limits()


@pytest.mark.parametrize("brief,opts,ok", [
    ("The clans stir. Who rules the highlands?", ["a", "b", "c"], True),
    ("One. Two. Three. Who rules?", ["a", "b", "c"], False),
    ("Who rules the highlands.", ["a", "b", "c"], False),
    ("Who rules?", ["a", "a", "c"], False),
    ("Who rules?", ["a", "b", "x" * 201], False),
    ("Who rules?", ["a", "b"], False),
])
def test_check_block(brief, opts, ok):
    assert (check_block(brief, opts, LIM) == []) is ok


def test_inquiry_prompt_states_the_limits():
    from chronicler.chron import prompt_path
    from chronicler.config import PROMPTS_DIR
    text = prompt_path(PROMPTS_DIR, "inquiry_block").read_text(encoding="utf-8")
    assert f"At most {LIM.brief_sentences} sentences" in text
    assert f"at most {LIM.option_chars} characters" in text
    assert f"more than {LIM.brief_sentences} sentences" in text
    assert f"more than {LIM.option_chars} characters" in text
    # Two definitions plus "does not happen"; the prompt says "two" in words.
    assert LIM.choice_options == 3 and "Exactly two answers" in text
    import re
    allowed = {LIM.brief_sentences, LIM.option_chars, 1, 2, 3, 4}
    assert {int(n) for n in re.findall(r"\d+", text)} <= allowed   # no stale number


def test_choice_error():
    assert choice_error(Choice(1, "  ")) and choice_error(Choice(1, "Clans.")) is None
    assert choice_error(Choice(4, "It does not happen.")) is None


def test_block_roundtrip():
    b = ChoiceBlock("cap", "Q?", ["a", "b"], ["d-1", "d-2"], "oops")
    assert ChoiceBlock.from_dict(b.to_dict()) == b


def test_cap_block_and_match():
    lines = [CanonLine(f"d-{i}", about, f"Decree number {i}.", f"D-{i}", None, None)
             for i, about in enumerate([["velm"], ["karth"], ["karth", "velm"], [], ["karth"]], 1)]
    b = cap_block(Decree("Tithes end.", "permanent", None, ["karth"]), lines, LIM)
    assert b.ids == ["d-2", "d-3", "d-5"] and b.brief.endswith("?") and check_block(b.brief, b.options, LIM) == []
    assert match_decree("D-4", lines) == "d-4" and match_decree("number 3", lines) == "d-3"
    assert match_decree("Decree", lines) is None and match_decree("zz", lines) is None


def test_inquiry_block_from_model(app):
    app.client = FakeClient(scripted_agent({"chronicler:inquiry_block": lambda kw: [chron_json(
        {"brief": "The passes empty. Who rules the highlands?", "definitions": ["The clans.", "A king."],
         "does_not_happen": "No one claims them yet."})]}))
    b = inquiry_block(app, {"inquiry": {"question": "Who rules?", "boundary": "b-1"},
                            "lead_up": ["Snow fell."]})
    assert b.options == ["The clans.", "A king.", "No one claims them yet."]
    assert payload_of(app.client.calls[0])["boundary"]["id"] == "b-1"


def test_confirm_block_from_model(app):
    app.client = FakeClient(scripted_agent({"chronicler:confirm_block": lambda kw: [chron_json(
        {"brief": "Which reading do you mean?", "versions": ["Strict.", "Loose."],
         "withdraw": "Withdraw it."})]}))
    v = Verdict("preflight", "pass", preflight={"status": "needs_confirmation", "conflicts": ["zz-9"]},
                notes="Ambiguous.")
    b = confirm_block(app, Decree("Tithes end.", "permanent", None, ["karth"]), v)
    assert b.kind == "confirm" and b.options == ["Strict.", "Loose.", "Withdraw it."]
    p = payload_of(app.client.calls[0])
    assert p["conflicts"] == [{"id": "zz-9", "text": ""}] and p["notes"] == "Ambiguous."
