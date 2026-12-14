from pathlib import Path

import pytest

import src
from src import config
from src.config import (DEFAULT_EFFORT, DEFAULT_MODELS, LOGS_DIR, PROMPT_CACHE_TTL, PROMPTS_DIR, AppConfig, Limits,
                        load_settings, world_config)
from src.prompts import CALL_KINDS

ROOT = Path(src.__file__).resolve().parent.parent


@pytest.fixture(autouse=True)
def no_user_files(tmp_path, monkeypatch):
    """No test reads the configuration or the preferences of the machine it runs on."""
    monkeypatch.setenv("CHRONICLER_CONFIG", str(tmp_path / "none.toml"))
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "none.json"))
    monkeypatch.delenv("CHRONICLER_LOG_DIR", raising=False)


def write(tmp_path, text: str) -> Path:
    path = tmp_path / "c.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_limits_are_the_spec_values():
    l = Limits()
    assert (l.kb_files, l.kb_file_chars, l.kb_total_chars, l.kb_description_chars) == (40, 20_000, 200_000, 200)
    assert (l.history_prefetch, l.history_recent_prompts, l.labels_shown) == (40, 3, 300)
    assert (l.answer_corrections, l.lint_revisions, l.call_retries, l.cut_off_retries) == (2, 3, 1, 2)
    assert not hasattr(l, "calls_per_tick") and not hasattr(l, "canon_world")
    assert PROMPT_CACHE_TTL == "1h"


def test_default_models_per_call_kind():
    assert set(DEFAULT_MODELS) == set(CALL_KINDS)
    assert DEFAULT_MODELS["step"] == DEFAULT_MODELS["genesis-world"] == "claude-sonnet-5-5"
    assert DEFAULT_MODELS["intake"] == DEFAULT_MODELS["span"] == "claude-haiku-5-5"


def test_every_call_kind_defaults_to_low_effort():
    assert DEFAULT_EFFORT == {k: "low" for k in CALL_KINDS}
    assert load_settings().effort == DEFAULT_EFFORT


def test_settings_file_is_beside_the_application(monkeypatch, tmp_path):
    monkeypatch.delenv("CHRONICLER_CONFIG", raising=False)
    assert config.default_config_path() == Path(config.__file__).resolve().parent.parent / "chronicler.toml"


def test_config_environment_variable_overrides_the_path(tmp_path, monkeypatch):
    monkeypatch.setenv("CHRONICLER_CONFIG", str(write(tmp_path, '[app]\nbranch = "main"\n')))
    assert load_settings().branch == "main"


def test_settings_defaults():
    s = load_settings()
    assert s.worlds_home == Path.home() / "Chronicler" / "worlds"
    assert (s.branch, s.remote) == ("master", "origin")
    assert (s.prompts_dir, s.logs_dir) == (PROMPTS_DIR, LOGS_DIR)
    assert (PROMPTS_DIR, LOGS_DIR) == (ROOT / "prompts", ROOT / "logs")


@pytest.mark.parametrize("text, message", [
    ("[limits]\nx = 1\n", "unknown limit: x"),
    ('[models]\nx = "m"\n', "unknown call kind: x"),
    ('[effort]\nx = "low"\n', "unknown call kind: x"),
])
def test_unknown_limit_and_unknown_model_key_raise(tmp_path, text, message):
    with pytest.raises(ValueError, match=message):
        load_settings(write(tmp_path, text))


def test_toml_overrides_limits_models_effort_and_paths(tmp_path):
    s = load_settings(write(tmp_path, '[app]\nworlds_home = "W"\nbranch = "main"\nremote = "up"\n'
                                      'prompts_dir = "P"\nlogs_dir = "L"\n'
                                      '[limits]\nongoing_shown = 5\n'
                                      '[models]\ngenesis-world = "some-model"\n'
                                      '[effort]\nstep = "high"\n'))
    assert (s.worlds_home, s.prompts_dir, s.logs_dir) == (Path("W"), Path("P"), Path("L"))
    assert (s.branch, s.remote, s.limits.ongoing_shown) == ("main", "up", 5)
    assert s.models == {**DEFAULT_MODELS, "genesis-world": "some-model"}
    assert s.effort == {**DEFAULT_EFFORT, "step": "high"}


def test_world_config(tmp_path):
    s = load_settings(write(tmp_path, '[app]\nworlds_home = "W"\nbranch = "main"\n[limits]\nongoing_shown = 5\n'))
    c = world_config(s, "valdoria")
    assert isinstance(c, AppConfig)
    assert (c.repo, c.world, c.branch, c.remote) == (Path("W/valdoria"), "valdoria", "main", "origin")
    assert (c.models, c.effort, c.prompts_dir) == (s.models, s.effort, s.prompts_dir)
    assert (c.limits, c.units, c.register) == (s.limits, s.units, s.register)


def test_logs_dir_environment_variable_wins(tmp_path, monkeypatch):
    path = write(tmp_path, '[app]\nlogs_dir = "L"\n')
    monkeypatch.setenv("CHRONICLER_LOG_DIR", str(tmp_path / "E"))
    assert load_settings(path).logs_dir == tmp_path / "E"


def test_settings_carry_units_and_register_from_prefs(tmp_path, monkeypatch):
    prefs = tmp_path / "prefs.json"
    prefs.write_text('{"units": "US", "register": 80}', encoding="utf-8")
    monkeypatch.setenv("CHRONICLER_PREFS", str(prefs))
    s = load_settings()
    assert (s.units, s.register) == ("US", 80)
    c = world_config(s, "testia")
    assert (c.units, c.register) == ("US", 80)
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "missing.json"))
    s = load_settings()
    assert (s.units, s.register) == ("SI", 50)


def test_textio_yaml_keeps_dates_as_strings():
    from src.textio import dump_yaml, load_yaml
    assert load_yaml("d: 1000-01-01\n") == {"d": "1000-01-01"}
    assert load_yaml(dump_yaml({"b": 1, "a": "é"})) == {"b": 1, "a": "é"}
