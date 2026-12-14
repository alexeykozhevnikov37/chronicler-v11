"""A world's files sit at the root of its repository: the slug is in the path once (plan 7, task 2)."""
import shutil
from pathlib import Path

import pytest

from chronicler.config import Settings, world_config
from chronicler.textio import write_text
from chronicler.worlds import list_worlds


@pytest.fixture
def root_repo(tmp_path, world, git_env, repo_cls):
    r = repo_cls.init(tmp_path / "testia", tmp_path / ".agents" / "testia")
    shutil.copytree(world, r.main, dirs_exist_ok=True)
    r.commit_main("genesis")
    r.tag_prompt(1)
    r.setup_agent_folder()
    return r


def test_world_path_has_the_slug_once():
    c = world_config(Settings(worlds_home=Path("H/worlds")), "ruruk")
    assert c.world_rel == ""
    assert (c.repo / c.world_rel).parts == ("H", "worlds", "ruruk")


def test_restore_tree_at_the_root_keeps_git_and_local_files(root_repo):
    base = root_repo.head()
    (root_repo.local_dir / "keep.txt").write_text("k", encoding="utf-8")
    write_text(root_repo.main / "factions" / "new.md", "x\n")
    root_repo.commit_main("add new")
    head = root_repo.restore_tree(base, "", "reset")
    assert head is not None and not (root_repo.main / "factions" / "new.md").exists()
    assert (root_repo.main / "world.yaml").exists() and (root_repo.local_dir / "keep.txt").exists()
    assert root_repo.is_clean()
    assert root_repo.restore_tree(base, "", "again") is None


def test_empty_under_means_the_whole_tree(root_repo):
    root_repo.start_call("T1-1-factions")
    write_text(root_repo.agent / "factions" / "new.md", "n\n")
    write_text(root_repo.agent / "README.md", "r\n")
    root_repo.commit_call("c")
    assert sorted(root_repo.changed_files("T1-1-factions", under="")) == ["README.md", "factions/new.md"]
    assert root_repo.changed_outside("T1-1-factions", "") == []
    root_repo.merge_call("T1-1-factions", "s", only=["factions/new.md"], under="")
    assert (root_repo.main / "factions" / "new.md").exists()
    assert not (root_repo.main / "README.md").exists()


def test_list_worlds_reads_the_root_layout(root_repo, tmp_path):
    got = list_worlds(Settings(worlds_home=tmp_path))
    assert [(w.id, w.name, w.date) for w in got] == [("testia", "Testia", "100-01-01")]


def test_old_layout_world_is_left_out(tmp_path, world, git_env, repo_cls):
    old = repo_cls.init(tmp_path / "old", tmp_path / ".agents" / "old")
    shutil.copytree(world, old.main / "worlds" / "old")
    old.commit_main("genesis")
    old.tag_prompt(1)
    assert list_worlds(Settings(worlds_home=tmp_path)) == []
