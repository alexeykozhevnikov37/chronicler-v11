import copy

import pytest

from src.config import Limits
from src.world import MAGIC_LEVELS, SHEET_SCHEMA, check_sheet, notes_lines, world_yaml

L = Limits()

SHEET = {"known_world": False, "magic": "low", "magic_notes": "Rare and costly.",
         "prolog": "Grain fills the valleys.", "world_notes": ["Keep the telling dry."], "imagined": [],
         "calendar": {"months": [{"name": "Sowing", "days": 30}, {"name": "Reaping", "days": 31}],
                      "seasons": [{"name": "Spring", "months": ["Sowing"]}], "start_date": "431-01-01"}}


def changed(**over):
    return {**copy.deepcopy(SHEET), **over}


def calendar(**over):
    return changed(calendar={**copy.deepcopy(SHEET["calendar"]), **over})


def test_sheet_schema_has_the_fields_of_the_sheet_and_no_name():
    assert SHEET_SCHEMA["required"] == ["known_world", "magic", "magic_notes", "prolog", "world_notes",
                                        "imagined", "calendar"]
    assert SHEET_SCHEMA["properties"]["known_world"] == {"type": "boolean"}
    assert SHEET_SCHEMA["properties"]["magic"]["enum"] == list(MAGIC_LEVELS) == ["none", "low", "medium", "high"]
    assert SHEET_SCHEMA["properties"]["calendar"]["required"] == ["months", "seasons", "start_date"]


def test_world_yaml_from_sheet():
    data = world_yaml(SHEET, "Valdoria")
    assert list(data) == ["name", "known_world", "magic", "magic_notes", "start_date", "calendar"]
    assert data["name"] == "Valdoria" and data["start_date"] == "431-01-01"
    assert data["calendar"] == {k: SHEET["calendar"][k] for k in ("months", "seasons")}


@pytest.mark.parametrize("sheet", [
    SHEET,
    changed(imagined=["x" * 500] * L.imagined_items),
    changed(known_world=True),
    changed(world_notes=["y" * L.note_chars] * L.notes_max),
])
def test_good_sheets_pass(sheet):
    assert check_sheet(sheet, L) == []


@pytest.mark.parametrize("sheet,field", [
    (changed(known_world=True, imagined=["A river kingdom."]), "imagined"),
    (changed(imagined=["x"] * (L.imagined_items + 1)), "imagined"),
    (changed(imagined=["  "]), "imagined[0]"),
    (changed(imagined=["two\nlines"]), "imagined[0]"),
    (changed(world_notes=["x"] * (L.notes_max + 1)), "world_notes"),
    (changed(world_notes=["y" * (L.note_chars + 1)]), "world_notes[0]"),
    (changed(world_notes=["two\nlines"]), "world_notes[0]"),
    (calendar(months=[]), "calendar"),
    (calendar(seasons=[{"name": "Spring", "months": ["Nowhere"]}]), "calendar"),
    (calendar(start_date="431-03-01"), "calendar.start_date"),
    (calendar(start_date="soon"), "calendar.start_date"),
    (calendar(start_date="-44-01-01"), "calendar.start_date"),
    (changed(prolog="  "), "prolog"),
])
def test_check_sheet_rules(sheet, field):
    assert [e.split(":")[0] for e in check_sheet(sheet, L)] == [field]


def test_notes_lines():
    assert notes_lines(["a", "b"]) == "- [n-01] a (source: P-0001)\n- [n-02] b (source: P-0001)\n"
    assert notes_lines([]) == ""
