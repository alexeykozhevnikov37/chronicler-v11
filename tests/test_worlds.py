import shutil
from pathlib import Path

import pytest

from src.config import Settings
from src.worlds import GENESIS_MARKER, WorldEntry, clean_unfinished, list_worlds, world_id


@pytest.mark.parametrize("name,id", [("Valdoria", "valdoria"), ("The Grey  Isles!", "the-grey-isles"),
                                     ("Ведьмак 3", "ведьмак-3")])
def test_world_id(name, id):
    assert world_id(name) == id


def test_world_id_needs_letters():
    with pytest.raises(ValueError, match="needs a letter or digit"):
        world_id("???")


def test_list_and_clean(tmp_path, world, git_env, repo_cls):
    s = Settings(worlds_home=tmp_path)
    done = repo_cls.init(tmp_path / "testia")
    shutil.copytree(world, done.main, dirs_exist_ok=True)
    done.commit_main("genesis"); done.tag_prompt(1)
    half = repo_cls.init(tmp_path / "half")
    (half.local_dir / GENESIS_MARKER).write_text("", encoding="utf-8")
    (tmp_path / "notes").mkdir()
    got = list_worlds(s)
    assert [(w.id, w.name, w.date) for w in got] == [("testia", "Testia", "100-01-01")]
    assert isinstance(got[0], WorldEntry) and len(got[0].changed) == 10
    assert clean_unfinished(s) == ["half"] and not (tmp_path / "half").exists()
    assert (tmp_path / "notes").exists() and (tmp_path / "testia").exists()


def test_locked_world_is_listed_as_blocked(tmp_path, world, git_env, repo_cls):
    s = Settings(worlds_home=tmp_path)
    repo = repo_cls.init(tmp_path / "testia")
    shutil.copytree(world, repo.main, dirs_exist_ok=True)
    repo.commit_main("genesis"); repo.tag_prompt(1)
    assert [w.blocked for w in list_worlds(s)] == [""]
    with repo.lock():
        [entry] = list_worlds(s)
        assert entry.id == "testia" and "pid=" in entry.blocked
    assert [w.blocked for w in list_worlds(s)] == [""]


def test_list_worlds_missing_home(tmp_path):
    assert list_worlds(Settings(worlds_home=tmp_path / "none")) == []
    assert clean_unfinished(Settings(worlds_home=tmp_path / "none")) == []


def test_read_genesis_debug_tolerates_a_missing_or_broken_file(tmp_path):
    from src.worlds import GENESIS_DEBUG, read_genesis_debug
    assert read_genesis_debug(tmp_path) == []
    (tmp_path / GENESIS_DEBUG).write_text('{not json', encoding='utf-8')
    assert read_genesis_debug(tmp_path) == []
    (tmp_path / GENESIS_DEBUG).write_text('{"a": 1}', encoding='utf-8')
    assert read_genesis_debug(tmp_path) == []
    (tmp_path / GENESIS_DEBUG).write_text('[{"kind": "chronicler"}]', encoding='utf-8')
    assert read_genesis_debug(tmp_path) == [{'kind': 'chronicler'}]
