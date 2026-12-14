"""Hardening from the whole-branch review of Plan 1."""
import os

import pytest

from chronicler.calendar import parse_date, parse_span
from chronicler.entity import dump_entity, load_entity
from chronicler.gitops import GitError, GuardResult, LockError
from chronicler.index import archive_sweep, build_index, restore
from chronicler.config import Limits
from chronicler.textio import write_text
from chronicler.tools import ToolBox, ToolError, minimal_set



# 1. writes
def test_write_text_encoding_error_creates_nothing(tmp_path):
    p = tmp_path / "sub" / "f.md"
    with pytest.raises(UnicodeEncodeError):
        write_text(p, "x\ud800")
    assert not p.exists() and not p.parent.exists()
    write_text(p, "old")
    with pytest.raises(UnicodeEncodeError):
        write_text(p, "x\ud800")
    assert p.read_bytes() == b"old"


def test_write_files_rejects_bad_content(world):
    b = ToolBox("factions", world, [], "tick", Limits())
    with pytest.raises(ToolError):
        b.write_files([{"path": "factions/new.md", "content": None}])
    with pytest.raises(ToolError):
        b.write_files([{"path": "factions/new.md", "content": "x\ud800"}])
    assert b.written == [] and not (world / "factions" / "new.md").exists()


# 2. under: a folder of the repository is the area a call may change (the world itself is the root)
AREA = "factions"


def _call_with_two_areas(repo):
    repo.start_call("T1-1-factions")
    write_text(repo.agent / AREA / "new.md", "n")
    write_text(repo.agent / AREA / "other.md", "o")
    write_text(repo.agent / "README.md", "r")
    repo.commit_call("call")


def test_changed_files_under(repo):
    _call_with_two_areas(repo)
    assert sorted(repo.changed_files("T1-1-factions", under=AREA)) == ["new.md", "other.md"]
    assert repo.changed_outside("T1-1-factions", AREA) == ["README.md"]
    assert "README.md" in repo.changed_files("T1-1-factions")


def test_merge_call_under(repo):
    _call_with_two_areas(repo)
    repo.merge_call("T1-1-factions", "s", only=["new.md"], under=AREA)
    assert (repo.main / AREA / "new.md").exists()
    assert not (repo.main / AREA / "other.md").exists()
    repo.finish_call("T1-1-factions")
    _call_with_two_areas(repo)
    repo.merge_call("T1-1-factions", "s2", under=AREA)
    assert (repo.main / AREA / "other.md").exists()
    assert not (repo.main / "README.md").exists()


# 3. lock
def test_lock_error_names_file_pid_and_remedy(repo, repo_cls):
    other = repo_cls(repo.main, repo.agent)
    with repo.lock():
        with pytest.raises(LockError) as ei:
            with other.lock():
                pass
    msg = str(ei.value)
    assert "lock" in msg and f"pid={os.getpid()}" in msg and "created=" in msg
    assert "delete" in msg
    assert not (repo.local_dir / "lock").exists()


# 4. calendar
@pytest.mark.parametrize("bad", ["100-01-01\n", "١٠٠-01-01", "100-٠١-01"])
def test_parse_date_rejects_newline_and_non_ascii(bad):
    with pytest.raises(ValueError):
        parse_date(bad)


@pytest.mark.parametrize("bad", ["١d", "1٢m"])
def test_parse_span_rejects_non_ascii_digits(bad):
    assert parse_span(bad) is None


def test_parse_span_trailing_newline_is_not_part_of_the_span_digits():
    assert parse_span("1d\n") == (parse_span("1d")[0], "")


# 5. guard
def test_guard_blocks_when_fetch_fails(repo, tamper):
    tamper.break_remote()
    head = repo.head()
    r = repo.guard()
    assert r.ok is False and r.abandoned is None and r.blocked.startswith("fetch failed:")
    assert repo.head() == head


def test_guard_blocks_when_remote_branch_missing(repo, tamper):
    tamper.empty_remote()
    r = repo.guard()
    assert r == GuardResult(False, None, "remote branch origin/master not found; "
                                         "push the first prompt before running")


# 6. index
def test_duplicate_ids_reported_not_overwritten(world):
    e = load_entity(world / "factions" / "velm.md", "factions/velm.md")
    e.id = "karth"
    write_text(world / "factions" / "zzz.md", dump_entity(e))
    ix = build_index(world)
    assert ix.active["karth"].path == "factions/karth.md"
    assert any("factions/karth.md" in m and "factions/zzz.md" in m for m in ix.errors)


def test_duplicate_between_domain_and_archive(world):
    e = load_entity(world / "factions" / "velm.md", "factions/velm.md")
    e.status = "ended"; e.fate = "Fell."; e.ongoing = []
    write_text(world / "_archive" / "factions" / "velm.md", dump_entity(e))
    ix = build_index(world)
    assert "velm" in ix.active and "velm" not in ix.tombstones
    assert any("factions/velm.md" in m and "_archive/factions/velm.md" in m for m in ix.errors)


def _end(world, path):
    e = load_entity(world / path, path); e.status = "ended"; e.fate = "Fell."; e.ongoing = []
    write_text(world / path, dump_entity(e))


def test_archive_sweep_refuses_to_overwrite(world):
    _end(world, "factions/velm.md")
    ix = build_index(world)
    write_text(world / "_archive" / "factions" / "velm.md", "occupied")
    with pytest.raises(FileExistsError) as ei:
        archive_sweep(world, ix)
    assert "_archive" in str(ei.value)
    assert (world / "factions" / "velm.md").exists()
    assert (world / "_archive" / "factions" / "velm.md").read_text() == "occupied"


def test_restore_refuses_to_overwrite(world):
    _end(world, "factions/velm.md")
    archive_sweep(world, build_index(world))
    ix = build_index(world)
    write_text(world / "factions" / "velm.md", "occupied")
    with pytest.raises(FileExistsError) as ei:
        restore(world, ix, "velm")
    assert "factions/velm.md" in str(ei.value)
    assert (world / "factions" / "velm.md").read_text() == "occupied"
    assert (world / "_archive" / "factions" / "velm.md").exists()


# 7. minimal_set
def test_minimal_set_skips_non_domain_roles():
    assert minimal_set("continuity", [], [], ["continuity", "factions", "bogus"]) == minimal_set(
        "continuity", [], [], ["factions"])


# 8. git env
@pytest.mark.git
def test_git_scrubs_inherited_repo_env(repo, monkeypatch, tmp_path):
    other = tmp_path / "elsewhere"
    other.mkdir()
    for k in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY", "GIT_COMMON_DIR"):
        monkeypatch.setenv(k, str(other / k))
    assert repo.head() == repo.head("HEAD")
    assert repo.live_prompts() == [1]
