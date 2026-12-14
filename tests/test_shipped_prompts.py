"""The six shipped prompts: they stand alone, name their tools and answer keys, and give the caps of Limits."""
import re
from pathlib import Path

import pytest

from src import config
from src.calendar import STANDARD_MONTHS, STANDARD_SEASONS, Calendar, parse_date
from src.config import Limits
from src.prompts import CALL_KINDS, prompt_name, required_prompt_names
from src.textio import load_yaml, read_text
from src.tools import WorldTools

L = Limits()
P = Path(config.PROMPTS_DIR)


def read(kind: str) -> str:
    return (P / prompt_name(kind)).read_text(encoding="utf-8")


@pytest.fixture
def tool_names(world):
    cal = Calendar.from_world(load_yaml(read_text(world / "world.yaml")))
    today = parse_date("100-01-01")
    return {kind: [s["name"] for s in WorldTools(world, kind, L, cal, today, 2).schemas()]
            for kind in ("step", "explore", "genesis-world")}


def test_prompts_folder_holds_exactly_the_eight_files():
    assert sorted(p.name for p in P.iterdir()) == sorted(required_prompt_names())


@pytest.mark.parametrize("kind", CALL_KINDS)
def test_no_trace_of_earlier_designs(kind):
    assert not re.search(r"\b(sub-?agents?|domain agents?|Continuity|canon|dossier|ticks?|inbox|observations file|"
                         r"tone guideline|v10)\b", read(kind), re.I)


@pytest.mark.parametrize("units", ["Units-SI.md", "Units-US.md"])
def test_units_texts_carry_no_trace_of_earlier_designs(units):
    assert not re.search(r"\b(agents?|domains?|canon)\b", (P / units).read_text(encoding="utf-8"), re.I)


@pytest.mark.parametrize("kind", ["step", "explore", "genesis-world"])
def test_every_tool_of_the_kind_is_named_and_no_other(kind, tool_names):
    tools = set(tool_names[kind])
    every = {t for names in tool_names.values() for t in names}
    text = read(kind)
    assert all(f"`{t}`" in text for t in tools)
    assert not any(f"`{t}`" in text for t in every - tools)


@pytest.mark.parametrize("kind", ["genesis-sheet", "intake", "span"])
def test_calls_without_tools_name_no_tool(kind, tool_names):
    every = {t for names in tool_names.values() for t in names}
    assert not any(f"`{t}`" in read(kind) for t in every)


@pytest.mark.parametrize("kind, keys", [
    ("step", ["headline", "narrative"]),
    ("explore", ["reply", "established"]),
    ("genesis-world", ["headline"]),
    ("genesis-sheet", ["question", "sheet", "known_world", "magic_notes", "prolog", "world_notes", "imagined",
                       "calendar"]),
    ("intake", ["status", "decree", "notes", "reason", "accepted", "declined", "unclear"]),
    ("span", ["years", "months", "days", "reason"]),
])
def test_answer_keys(kind, keys):
    text = read(kind)
    assert all(f"`{k}`" in text for k in keys)


@pytest.mark.parametrize("kind, values", [
    ("step", [L.kb_files, L.kb_description_chars, L.boundaries_max, L.ongoing_max, L.ongoing_chars,
              L.history_summary_chars, L.history_description_chars, L.history_about_max, L.label_chars,
              L.headline_chars, L.narrative_words, L.inquiries_per_step, L.option_chars]),
    ("explore", [L.reply_words, L.history_summary_chars]),
    ("genesis-world", [L.genesis_history, L.kb_files, L.boundaries_max]),
    ("genesis-sheet", [L.genesis_questions, L.imagined_items, L.notes_max, L.note_chars]),
    ("intake", [L.notes_max, L.note_chars]),
    ("span", [L.span_min_days, L.span_max_years]),
])
def test_caps_equal_limits(kind, values):
    text = read(kind).replace(",", "")
    assert all(re.search(rf"\b{v}\b", text) for v in values)


def test_genesis_sheet_gives_the_standard_calendar_of_the_code():
    """The app shows "Standard" only for the calendar it knows, seasons in their order; the prompt must ask for it."""
    text = read("genesis-sheet")
    seasons = tuple((name, tuple(months)) for name, *months in
                    re.findall(r"\b([A-Z][a-z]+) \(([A-Z][a-z]+), ([A-Z][a-z]+), ([A-Z][a-z]+)\)", text))
    assert seasons == STANDARD_SEASONS
    assert "January to December" in text and STANDARD_MONTHS[0][0] == "January" and STANDARD_MONTHS[-1][0] == "December"
    assert dict(STANDARD_MONTHS)["February"] == 28 and "February 28 days" in text


def test_step_prompt_names_the_register_ends_and_the_reread_rule():
    t = read("step")
    assert "Realistic" in t and "Mythic" in t and "read" in t.lower() and "again" in t.lower()
