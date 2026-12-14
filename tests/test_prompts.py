import pytest

from src.prompts import CALL_KINDS, compose_system, prompt_name, required_prompt_names, verify_prompts


def test_call_kinds_and_prompt_names():
    assert CALL_KINDS == ("step", "explore", "genesis-sheet", "genesis-world", "intake", "span")
    assert prompt_name("genesis-world") == "Chronicler-genesis-world-prompt.md"


def test_required_names():
    assert sorted(required_prompt_names()) == sorted(
        [f"Chronicler-{k}-prompt.md" for k in CALL_KINDS] + ["Units-SI.md", "Units-US.md"])


def test_verify_accepts_a_complete_folder(prompts):
    verify_prompts(prompts)


def test_verify_names_every_missing_file(prompts):
    gone = ("Chronicler-step-prompt.md", "Units-US.md")
    for name in gone:
        (prompts / name).unlink()
    with pytest.raises(FileNotFoundError) as error:
        verify_prompts(prompts)
    for name in gone:
        assert name in str(error.value)


def test_compose_system_puts_units_first(prompts):
    assert compose_system(prompts, "step", "US") == "UNITS=US\n\nKIND=step\n"


def test_composing_with_a_missing_prompt_names_the_file(prompts):
    (prompts / "Chronicler-span-prompt.md").unlink()
    with pytest.raises(FileNotFoundError, match="Chronicler-span-prompt.md"):
        compose_system(prompts, "span", "SI")
