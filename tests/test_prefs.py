import pytest

from chronicler.prefs import (TONES, UNITS, clean_tone_note, load_tone, load_units, prefs_path, save_tone,
                              save_units)


def test_default_is_si(tmp_path):
    assert UNITS == ("SI", "US")
    assert load_units(tmp_path / "none.json") == "SI"


def test_round_trip(tmp_path):
    p = tmp_path / "sub" / "prefs.json"
    save_units(p, "US")
    assert load_units(p) == "US" and p.read_bytes().endswith(b"\n")
    save_units(p, "SI")
    assert load_units(p) == "SI"


def test_broken_or_unknown_file_gives_si(tmp_path):
    p = tmp_path / "prefs.json"
    p.write_text("{not json", encoding="utf-8")
    assert load_units(p) == "SI"
    p.write_text('{"units": "furlongs"}', encoding="utf-8")
    assert load_units(p) == "SI"
    p.write_text("[1]", encoding="utf-8")
    assert load_units(p) == "SI"


def test_unknown_value_is_rejected_on_save(tmp_path):
    with pytest.raises(ValueError):
        save_units(tmp_path / "p.json", "furlongs")


def test_prefs_path_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "x.json"))
    assert prefs_path() == tmp_path / "x.json"


def test_tone_defaults_and_round_trip(tmp_path):
    p = tmp_path / "prefs.json"
    assert TONES == ("all-round", "epic", "realistic", "intrigue", "other")
    assert load_tone(tmp_path / "none.json", 200) == ("all-round", "")
    save_tone(p, "epic")
    assert load_tone(p, 200) == ("epic", "")
    save_tone(p, "other", "Dry and grim")
    assert load_tone(p, 200) == ("other", "Dry and grim")
    save_tone(p, "realistic", "dropped: only `other` keeps a note")
    assert load_tone(p, 200) == ("realistic", "")


def test_tone_and_units_do_not_erase_each_other(tmp_path):
    p = tmp_path / "prefs.json"
    save_units(p, "US")
    save_tone(p, "epic")
    assert load_units(p) == "US" and load_tone(p, 200) == ("epic", "")
    save_units(p, "SI")
    assert load_tone(p, 200) == ("epic", "")


def test_broken_or_unknown_tone_gives_the_default(tmp_path):
    p = tmp_path / "prefs.json"
    for text in ("{not json", '{"tone": "grim"}', "[1]", '{"tone": 5}'):
        p.write_text(text, encoding="utf-8")
        assert load_tone(p, 200) == ("all-round", "")
    with pytest.raises(ValueError):
        save_tone(p, "grim")


def test_tone_note_is_one_line_and_capped(tmp_path):
    assert clean_tone_note("  two\nlines  here ", 200) == "two lines here"
    assert clean_tone_note("x" * 300, 200) == "x" * 200
    p = tmp_path / "prefs.json"
    p.write_text('{"tone": "other", "tone_note": "a\\nb ' + "y" * 300 + '"}', encoding="utf-8")
    tone, note = load_tone(p, 20)
    assert tone == "other" and len(note) <= 20 and "\n" not in note
