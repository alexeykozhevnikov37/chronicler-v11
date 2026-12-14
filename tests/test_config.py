from pathlib import Path

import pytest


def test_limits_defaults():
    from chronicler.config import Limits
    l = Limits()
    assert (l.dossier_own, l.max_turns) == (25, 50)
    assert (l.dossier_candidates, l.dossier_reserved_oldest, l.canon_line_chars, l.log_bytes) == (40, 4, 700, 5_000_000)
    assert l.tool_batch_files >= l.dossier_own + 5
    assert (l.traits_max, l.imagined_items) == (3, 40)


def test_plan_9_limits():
    from chronicler.config import Limits
    l = Limits()
    assert (l.canon_line_chars, l.observations_max, l.observation_chars, l.explore_observation_rows) == (700, 40, 200, 1)
    assert (l.report_words, l.headline_chars, l.genesis_entities) == (1000, 140, 40)
    assert (l.genesis_max_tokens, l.domain_max_tokens, l.cut_off_retries) == (32000, 32000, 2)
    assert not hasattr(l, "upstream_events")


def test_settings_defaults_and_file(tmp_path, monkeypatch):
    from pathlib import Path
    from chronicler.config import load_settings, world_config
    monkeypatch.setenv("CHRONICLER_CONFIG", str(tmp_path / "none.toml"))
    s = load_settings()
    assert s.worlds_home == Path.home() / "Chronicler" / "worlds" and s.remote == "origin"
    p = tmp_path / "c.toml"
    p.write_text('[app]\nworlds_home="W"\n[limits]\nongoing_shown=5\n', encoding="utf-8")
    s = load_settings(p)
    c = world_config(s, "valdoria")
    assert (c.repo, c.agent, c.world) == (Path("W/valdoria"), Path("W/.agents/valdoria"), "valdoria")
    assert c.limits.ongoing_shown == 5 and c.world_rel == ""
    p.write_text('[limits]\nnope=1\n', encoding="utf-8")
    with pytest.raises(ValueError):
        load_settings(p)


def test_settings_env_path_models_and_prompts(tmp_path, monkeypatch):
    from chronicler.config import PROMPTS_DIR, load_settings
    p = tmp_path / "e.toml"
    p.write_text('[app]\nbranch="main"\nprompts_dir="p"\n[models]\neconomy="claude-sonnet-5-5"\n'
                 '[effort]\neconomy="low"\n', encoding="utf-8")
    monkeypatch.setenv("CHRONICLER_CONFIG", str(p))
    s = load_settings()
    assert s.branch == "main" and s.prompts_dir.name == "p" and s.effort["economy"] == "low"
    assert s.models["economy"] == "claude-sonnet-5-5" and s.models["factions"] == "claude-haiku-5-5"
    assert PROMPTS_DIR.name == "prompts"
    p.write_text('[models]\nbard="x"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="bard"):
        load_settings()


def test_plan4_limits():
    from chronicler.config import Limits
    l = Limits()
    assert (l.genesis_questions, l.genesis_corrections, l.choice_options, l.option_chars,
            l.brief_sentences, l.explore_questions, l.confirm_preflights, l.ongoing_shown,
            l.load_rows, l.ongoing_rows) == (3, 1, 3, 200, 3, 1, 1, 7, 5, 5)


def test_roles_tables():
    from chronicler import roles
    assert roles.ROLES[0] == "environment" and roles.ROLES[-1] == "continuity"
    assert roles.FOLDER["conflict"] == "conflicts" and roles.TECH_FILE["environment"] is None
    assert roles.TECH_READ["arcana"] == ("general", "arcana")
    assert roles.owner_of("conflicts/border-feud.md") == "conflict"
    assert roles.owner_of("canon/general.md") is None


def test_textio_yaml_keeps_dates_as_strings():
    from chronicler.textio import dump_yaml, load_yaml
    assert load_yaml("d: 1000-01-01\n") == {"d": "1000-01-01"}
    assert load_yaml(dump_yaml({"b": 1, "a": "é"})) == {"b": 1, "a": "é"}


def test_world_fixture(world):
    assert (world / "factions" / "karth.md").exists()


def test_new_limits():
    from chronicler.config import Limits
    l = Limits()
    assert (l.max_tokens, l.calls_per_tick, l.report_corrections, l.lint_revisions) == (16000, 16, 3, 3)


def test_default_models(tmp_path):
    from chronicler.config import AppConfig
    m = AppConfig(repo=tmp_path, agent=tmp_path, world="t").models
    assert m["economy"] == m["conflict"] == "claude-haiku-5-5"
    assert m["continuity"] == m["chronicler"] == "claude-sonnet-5-5"


def test_plan3_limits():
    from chronicler.config import Limits
    l = Limits()
    assert (l.followups_per_tick, l.audit_revisions, l.inquiries_per_step, l.call_retries) == (3, 3, 2, 1)


def test_easy_chronicler_calls_default_to_haiku():
    from chronicler.config import DEFAULT_MODELS, chronicler_model_key
    for kind in ("intake", "span", "explore_answer", "genesis-turn", "genesis-world", "genesis-fix",
                 "genesis-environment", "genesis-arcana", "genesis-population", "genesis-economy",
                 "genesis-culture", "genesis-factions", "genesis-conflict"):
        assert DEFAULT_MODELS[chronicler_model_key(kind)] == "claude-haiku-5-5"
    assert DEFAULT_MODELS["chronicler"] == "claude-sonnet-5-5"
    assert chronicler_model_key("chronicle") not in DEFAULT_MODELS


def test_chronicler_model_can_be_set_per_kind(tmp_path):
    from chronicler.config import load_settings
    f = tmp_path / "c.toml"
    f.write_text('[models]\nchronicler_chronicle = "m-x"\nchronicler_intake = "m-y"\n', encoding="utf-8")
    m = load_settings(f).models
    assert m["chronicler_chronicle"] == "m-x" and m["chronicler_intake"] == "m-y"
    assert m["chronicler_span"] == "claude-haiku-5-5"


def test_a_genesis_kind_can_have_its_own_model(tmp_path):
    from chronicler.config import chronicler_model_key, load_settings
    from chronicler.prompts import genesis_kind
    f = tmp_path / "c.toml"
    f.write_text('[models]\nchronicler_genesis-world = "some-model"\n', encoding="utf-8")
    m = load_settings(f).models
    assert genesis_kind("world") == "genesis-world"
    assert m[chronicler_model_key(genesis_kind("world"))] == "some-model"


def test_unknown_chronicler_kind_in_models_is_rejected(tmp_path):
    import pytest
    from chronicler.config import load_settings
    f = tmp_path / "c.toml"
    f.write_text('[models]\nchronicler_nope = "m"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="unknown role"):
        load_settings(f)


def test_logs_dir_default_is_the_project_logs_folder(tmp_path, monkeypatch):
    import chronicler
    from chronicler.config import load_settings
    monkeypatch.delenv("CHRONICLER_LOG_DIR", raising=False)
    s = load_settings(tmp_path / "none.toml")
    assert s.logs_dir == Path(chronicler.__file__).resolve().parent.parent / "logs"


def test_logs_dir_from_toml_and_env(tmp_path, monkeypatch):
    from chronicler.config import load_settings
    monkeypatch.delenv("CHRONICLER_LOG_DIR", raising=False)
    p = tmp_path / "c.toml"
    p.write_text('[app]\nlogs_dir = "L"\n', encoding="utf-8")
    assert load_settings(p).logs_dir == Path("L")
    monkeypatch.setenv("CHRONICLER_LOG_DIR", str(tmp_path / "E"))
    assert load_settings(p).logs_dir == tmp_path / "E"


def test_settings_read_units_from_prefs(tmp_path, monkeypatch):
    from chronicler.config import load_settings
    prefs = tmp_path / "prefs.json"
    prefs.write_text('{"units": "US"}', encoding="utf-8")
    monkeypatch.setenv("CHRONICLER_PREFS", str(prefs))
    assert load_settings(tmp_path / "none.toml").units == "US"
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "missing.json"))
    assert load_settings(tmp_path / "none.toml").units == "SI"


def test_settings_read_tone_from_prefs(tmp_path, monkeypatch):
    from chronicler.config import TONE_DIR, load_settings, world_config
    prefs = tmp_path / "prefs.json"
    prefs.write_text('{"tone": "other", "tone_note": "Dry and grim"}', encoding="utf-8")
    monkeypatch.setenv("CHRONICLER_PREFS", str(prefs))
    s = load_settings(tmp_path / "none.toml")
    assert (s.tone, s.tone_note, s.tone_dir) == ("other", "Dry and grim", TONE_DIR)
    c = world_config(s, "testia")
    assert (c.tone, c.tone_note, c.tone_dir) == ("other", "Dry and grim", TONE_DIR)
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "missing.json"))
    assert load_settings(tmp_path / "none.toml").tone == "all-round"


def test_tone_dir_comes_from_the_app_table(tmp_path, monkeypatch):
    from chronicler.config import load_settings
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "missing.json"))
    p = tmp_path / "c.toml"
    p.write_text('[app]\ntone_dir = "T"\n', encoding="utf-8")
    assert load_settings(p).tone_dir == Path("T")


def test_every_agent_defaults_to_low_effort(tmp_path, monkeypatch):
    from chronicler.config import DEFAULT_EFFORT, chronicler_model_key, load_settings
    from chronicler.prompts import CHRONICLER_KINDS
    from chronicler.roles import ROLES
    monkeypatch.setenv("CHRONICLER_CONFIG", str(tmp_path / "none.toml"))
    s = load_settings()
    assert s.effort == DEFAULT_EFFORT
    keys = [*ROLES, "chronicler", *(chronicler_model_key(k) for k in CHRONICLER_KINDS)]
    assert all(s.effort[k] == "low" for k in keys)
    p = tmp_path / "e.toml"
    p.write_text('[effort]\nfactions="high"\n', encoding="utf-8")
    monkeypatch.setenv("CHRONICLER_CONFIG", str(p))
    s = load_settings()
    assert s.effort["factions"] == "high" and s.effort["economy"] == "low"
