import pytest

from src.blocks import Choice, ChoiceBlock, check_block, choice_error, result_of
from src.config import Limits

L = Limits()
BRIEF = "Ships sail west. What do they find?"
OPTIONS = ["An empty ocean.", "A second continent.", "The fleet turns back."]


def test_block_round_trips_through_a_dict():
    b = ChoiceBlock(BRIEF, OPTIONS, "b-01", error="Again.")
    assert b.kind == "inquiry" and ChoiceBlock.from_dict(b.to_dict()) == b
    assert b.to_dict()["options"] == OPTIONS and ChoiceBlock(BRIEF, OPTIONS, "b-01").error == ""


def test_only_an_empty_own_text_is_an_error():
    assert choice_error(Choice(1, "  \n")) and choice_error(Choice(1, "Land.")) is None
    assert choice_error(Choice(2, "")) is None


def test_result_of_numbers_the_generated_options_from_one():
    assert result_of(Choice(1, "Ice.")) == {"choice": "own", "text": "Ice."}
    assert result_of(Choice(2, "a")) == {"choice": "1", "text": "a"}
    assert result_of(Choice(4, "c")) == {"choice": "3", "text": "c"}


def test_a_good_block_has_no_errors():
    assert check_block(BRIEF, OPTIONS, L) == []
    assert check_block("A. B. C?", ["x" * L.option_chars, "y", "z"], L) == []


@pytest.mark.parametrize("brief, options", [
    ("A. B. C. D?", OPTIONS),
    ("Ships sail west.", OPTIONS),
    ("", OPTIONS),
    (BRIEF, OPTIONS[:2]),
    (BRIEF, [*OPTIONS, "More."]),
    (BRIEF, ["x" * (L.option_chars + 1), "b", "c"]),
    (BRIEF, [" ", "b", "c"]),
    (BRIEF, ["a", "a", "c"]),
])
def test_bad_blocks(brief, options):
    assert check_block(brief, options, L)
