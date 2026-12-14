import pytest

from src.config import Limits
from src.prefs import UNITS, load_register, load_units, prefs_path, save_register, save_units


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


def test_register_default_when_missing_invalid_or_off_step(tmp_path):
    p = tmp_path / "preferences.json"
    assert load_register(p, Limits()) == 50
    for bad in ('{"register": 55}', '{"register": 110}', '{"register": -10}', '{"register": "x"}',
                '{"register": true}', '{"register": 80.0}', "not json"):
        p.write_text(bad, encoding="utf-8")
        assert load_register(p, Limits()) == 50, bad


def test_register_follows_the_limits(tmp_path):
    p = tmp_path / "preferences.json"
    lim = Limits(register_step=5, register_default=20)
    assert load_register(p, lim) == 20
    save_register(p, 55)
    assert load_register(p, lim) == 55


def test_saving_register_keeps_units(tmp_path):
    p = tmp_path / "preferences.json"
    save_units(p, "US")
    save_register(p, 80)
    assert (load_units(p), load_register(p, Limits())) == ("US", 80)
