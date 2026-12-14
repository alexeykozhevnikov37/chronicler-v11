import pytest

from chronicler.notes import *
from chronicler.config import Limits

def test_notes():
    assert parse_notes("") == ([], [])
    ns, errs = parse_notes("- [n-01] Name towns in the old tongue. (source: P-0003)\n- broken\n")
    assert ns == [Note("n-01", "Name towns in the old tongue.", "P-0003")] and len(errs) == 1
    assert validate_notes([Note(f"n-{i:02d}", "x", "P-0001") for i in range(31)], Limits())

def test_notes_length_and_dupes():
    msgs = validate_notes([Note("n-01", "x" * 201, "P-1"), Note("n-01", "y", "P-1")], Limits())
    assert any("200" in m for m in msgs) and any("duplicate" in m for m in msgs)

def test_check_wishes():
    old = [Note("n-01", "Old.", "P-0001"), Note("n-02", "Older.", "P-0001")]
    lim = Limits(notes_max=3, note_chars=10)
    assert check_wishes([("Fine.", None)], old, lim) == []
    assert check_wishes([("Fine.", "n-02")], old, lim) == []
    assert any("cap is 10" in m for m in check_wishes([("x" * 11, None)], old, lim))
    assert any("empty" in m for m in check_wishes([(" \n", None)], old, lim))
    assert any("not an existing" in m for m in check_wishes([("A.", "n-09")], old, lim))
    assert any("already replaced" in m for m in check_wishes([("A.", "n-01"), ("B.", "n-01")], old, lim))
    assert any("cap is 3" in m for m in check_wishes([("A.", None), ("B.", None)], old, lim))
    assert check_wishes([("A.", None), ("B.", "n-01")], old, lim) == []


def test_apply_notes_rejects_what_check_would():
    with pytest.raises(ValueError):
        apply_notes([], [("A.", "n-01")], 2, Limits())
    with pytest.raises(ValueError):
        apply_notes([], [("x" * 201, None)], 2, Limits())


def test_render_notes():
    assert render_notes([]) == ""
    ns = [Note("n-01", "Name towns in the old tongue.", "P-0003"), Note("n-02", "No puns.", "P-0004")]
    text = render_notes(ns)
    assert text == ("- [n-01] Name towns in the old tongue. (source: P-0003)\n"
                    "- [n-02] No puns. (source: P-0004)\n")
    assert parse_notes(text) == (ns, [])
