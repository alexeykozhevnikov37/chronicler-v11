"""The same checks run against FakeRepo and real git, so the fake cannot drift from gitops.Repo."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

import pytest

from src.gitops import GuardResult, GitError, Repo
from src.textio import write_text
from tests.repo_builders import Tamper, build_genesis_repo


@pytest.fixture(params=["fake", pytest.param("real", marks=pytest.mark.git)])
def any_cls(request, git_env):
    if request.param == "fake":
        from tests.fake_repo import FakeRepo
        return FakeRepo
    return Repo


@pytest.fixture
def any_repo(any_cls, world, tmp_path):
    return build_genesis_repo(any_cls, world, tmp_path)


@pytest.fixture
def tamper(any_repo, tmp_path):
    return Tamper(any_repo, tmp_path)


def test_commit_main_returns_none_when_clean(any_repo):
    assert any_repo.commit_main("again") is None
    assert any_repo.subjects("P-0001..HEAD") == []


def test_tag_prompt_twice_raises_git_error(any_repo):
    with pytest.raises(GitError):
        any_repo.tag_prompt(1)


def test_subjects_of_one_ref_lists_all_ancestors(any_repo):
    write_text(any_repo.main / "a.txt", "a")
    any_repo.commit_main("second")
    assert any_repo.subjects("HEAD") == ["second", "genesis"]
    assert any_repo.subjects() == ["second", "genesis"]
    assert any_repo.commit_count("HEAD") == 2


def test_subjects_and_last_subject(any_repo):
    write_text(any_repo.main / "a.txt", "a")
    sha = any_repo.commit_main("first new")
    write_text(any_repo.main / "b.txt", "b")
    any_repo.commit_main("second new")
    assert any_repo.last_subject() == "second new"
    assert any_repo.subjects()[:2] == ["second new", "first new"]
    assert any_repo.subjects(f"{sha}..HEAD") == ["second new"]
    assert any_repo.subjects("HEAD..HEAD") == []


def test_commit_count(any_repo):
    base = any_repo.head()
    write_text(any_repo.main / "a.txt", "a")
    any_repo.commit_main("one")
    write_text(any_repo.main / "b.txt", "b")
    any_repo.commit_main("two")
    assert any_repo.commit_count(f"{base}..HEAD") == 2
    assert any_repo.commit_count("HEAD..HEAD") == 0


def test_is_clean_main(any_repo):
    assert any_repo.is_clean()
    write_text(any_repo.main / "dirty.txt", "x")
    assert not any_repo.is_clean()
    any_repo.commit_main("now clean")
    assert any_repo.is_clean()


def test_history_text_contains_subjects_bodies_and_patches(any_repo):
    write_text(any_repo.main / "current.md", "Current as of 100-01-01.\nunique-patch-line\n")
    any_repo.commit_main("history subject\n\nbody-text-here")
    text = any_repo.history_text()
    assert "history subject" in text and "body-text-here" in text and "unique-patch-line" in text


def test_reset_main_removes_untracked_and_restores_deleted(any_repo):
    (any_repo.main / "world.yaml").unlink()
    write_text(any_repo.main / "junk" / "x.txt", "x")
    write_text(any_repo.main / "knowledge" / "extra.md", "e")
    any_repo.reset_main("HEAD")
    assert (any_repo.main / "world.yaml").exists()
    assert not (any_repo.main / "junk").exists()
    assert not (any_repo.main / "knowledge" / "extra.md").exists()
    assert any_repo.is_clean()


def test_commit_diff_is_limited_to_the_given_paths(any_repo):
    write_text(any_repo.main / "knowledge" / "new.md", "x\n")
    sha = any_repo.commit_main("add new")
    assert "knowledge/new.md" in any_repo.commit_diff(sha, ["knowledge"])
    assert any_repo.commit_diff(sha, ["chronicle"]) == ""
    assert any_repo.commit_diff(sha, []) == ""


def test_commit_diff_of_first_commit_raises_git_error(any_repo):
    with pytest.raises(GitError):
        any_repo.commit_diff(any_repo.head("P-0001"), ["world.yaml"])


def test_show_and_tag_date(any_repo):
    assert any_repo.show("P-0001", "world.yaml").startswith("name: Testia")
    assert any_repo.show("P-0001", "nope.txt") is None
    assert re.fullmatch(r"\d+-\d\d-\d\d", any_repo.tag_date("P-0001"))


def test_unicode_and_space_paths_commit_and_diff(any_repo):
    path = "Карта мира/Северный берег.md"
    write_text(any_repo.main / path, "берег\n")
    sha = any_repo.commit_main("unicode")
    assert path in any_repo.commit_diff(sha, [path])


def test_second_instance_sees_the_same_history(any_repo):
    other = type(any_repo)(any_repo.main)
    assert other.head() == any_repo.head()
    assert other.live_prompts() == any_repo.live_prompts()
    assert other.subjects("P-0001..HEAD") == any_repo.subjects("P-0001..HEAD")


def test_short_sha_prefixes_differ_across_commits(any_repo):
    heads = []
    for i in range(10):
        write_text(any_repo.main / f"f{i}.txt", str(i))
        any_repo.commit_main(f"c{i}")
        heads.append(any_repo.head()[:8])
    assert len(set(heads)) == 10


def test_head_accepts_every_ref_form_the_app_uses(any_repo):
    head = any_repo.head()
    assert len(head) == 40
    assert any_repo.head("HEAD") == head
    assert any_repo.head("master") == head
    assert any_repo.head("P-0001") == head
    assert any_repo.head(head[:8]) == head
    assert any_repo.head("origin/master") == head


def test_unknown_ref_raises_git_error(any_repo):
    with pytest.raises(GitError):
        any_repo.head("no-such-ref")


def test_tag_date_is_local_date_of_commit(any_repo):
    now = datetime.now().astimezone()
    allowed = {now.strftime("%Y-%m-%d"), (now - timedelta(days=1)).strftime("%Y-%m-%d")}
    assert any_repo.tag_date("P-0001") in allowed


def test_guard_abandons_unfinished_work(any_repo):
    repo = any_repo
    assert repo.guard() == GuardResult(True, None, None)
    write_text(repo.main / "state.yaml", "date: 105-01-01\n")
    repo.commit_main("tick")
    write_text(repo.main / "current.md", "Current as of 105-01-01.\n")
    g = repo.guard()
    assert g.ok and g.abandoned.startswith("abandoned/")
    assert g.abandoned in repo._tags()
    assert repo.head() == repo.head("P-0001")
    assert repo.is_clean()


def test_guard_blocks_on_foreign_commit(any_repo, tamper):
    sha = tamper.add_foreign_commit("note.txt", "hi")
    head = any_repo.head()
    tags = any_repo._tags()
    g = any_repo.guard()
    assert not g.ok and g.abandoned is None and sha in g.blocked
    assert (any_repo.main / "note.txt").exists()
    assert any_repo.head() == head and any_repo._tags() == tags


def test_unpushed_tag_and_special_tags_survive_guard(any_repo):
    repo = any_repo
    write_text(repo.main / "state.yaml", "date: 110-01-01\n")
    repo.commit_main("tick")
    repo.tag_prompt(2)                                   # not pushed
    repo.guard()  # blocked: master not pushed yet; tags must survive anyway
    assert repo.live_prompts() == [1, 2] and repo.next_prompt() == 3
    repo.push_prompt(2)
    write_text(repo.main / "state.yaml", "date: 120-01-01\n")
    repo.commit_main("tick2")
    g = repo.guard()                                     # abandons tick2
    assert g.abandoned
    repo.rewind()
    repo.guard()
    tags = repo._tags()
    assert "rewound/P-0002" in tags and g.abandoned in tags and repo.next_prompt() == 3


def test_prompts_and_rewind(any_repo):
    repo = any_repo
    assert repo.live_prompts() == [1] and repo.next_prompt() == 2
    with pytest.raises(GitError):
        repo.rewind()                                   # Genesis cannot be rewound
    write_text(repo.main / "state.yaml", "date: 110-01-01\n")
    repo.commit_main("tick")
    repo.tag_prompt(2)
    repo.push_prompt(2)
    r = repo.rewind()
    assert (r.number, r.back_to, r.commits) == (2, "P-0001", 1)
    assert repo.live_prompts() == [1] and repo.next_prompt() == 3 and repo.head() == repo.head("P-0001")
    assert repo.is_clean()
    assert repo.guard().ok                              # remote was force-pushed too


def test_no_remote_guard_and_push(any_cls, world, tmp_path):
    r = build_genesis_repo(any_cls, world, tmp_path, with_remote=False)
    assert not r.has_remote() and r.guard().ok
    r.fetch()
    assert r.show("P-0001", "world.yaml").startswith("name: Testia")
    r.tag_prompt(2)
    r.push_prompt(2)
    r.rewind()
    assert r.live_prompts() == [1]


def test_drop_remote_makes_guard_pass_without_remote(any_repo, tamper):
    tamper.drop_remote()
    assert not any_repo.has_remote()
    assert any_repo.guard().ok


def test_has_remote(any_repo):
    assert any_repo.has_remote()


def test_rewind_refuses_foreign_commits(any_repo, tamper):
    write_text(any_repo.main / "state.yaml", "date: 110-01-01\n")
    any_repo.commit_main("tick")
    any_repo.tag_prompt(2)
    any_repo.push_prompt(2)
    tamper.add_foreign_commit("note.txt", "hi")
    with pytest.raises(GitError, match="commits not made by the Chronicler"):
        any_repo.rewind()
    assert any_repo.live_prompts() == [1, 2]


def test_guard_reports_failed_fetch(any_repo, tamper):
    tamper.break_remote()
    head = any_repo.head()
    r = any_repo.guard()
    assert r.ok is False and r.abandoned is None and r.blocked.startswith("fetch failed:")
    assert any_repo.head() == head


def test_guard_blocks_when_remote_branch_missing(any_repo, tamper):
    tamper.empty_remote()
    r = any_repo.guard()
    assert r == GuardResult(False, None, "remote branch origin/master not found; "
                                         "push the first prompt before running")


def test_changed_paths_lists_edits_new_and_deleted_files(any_repo):
    w = any_repo.main
    write_text(w / "current.md", "x\n")
    write_text(w / "knowledge" / "new file.md", "y\n")
    (w / "knowledge" / "lands.md").unlink()
    assert any_repo.changed_paths("P-0001") == ["current.md", "knowledge/lands.md", "knowledge/new file.md"]


def test_changed_paths_is_empty_on_a_clean_tree(any_repo):
    assert any_repo.changed_paths("P-0001") == []


def test_changed_paths_compares_the_tree_with_the_ref_not_the_index(any_repo):
    w = any_repo.main
    lands = (w / "knowledge" / "lands.md").read_bytes()
    (w / "knowledge" / "lands.md").unlink()
    any_repo.commit_main("drop")
    assert any_repo.changed_paths("P-0001") == ["knowledge/lands.md"]
    (w / "knowledge" / "lands.md").write_bytes(lands)        # untracked now, but as it was at the ref
    assert any_repo.changed_paths("P-0001") == []
    assert any_repo.changed_paths("HEAD") == ["knowledge/lands.md"]
    assert not any_repo.is_clean()


def test_lock_info(any_repo):
    assert any_repo.lock_info() is None
    with any_repo.lock():
        assert "pid=" in any_repo.lock_info()
    assert any_repo.lock_info() is None


def _second_prompt(repo) -> None:
    write_text(repo.main / "state.yaml", "date: 110-01-01\n")
    repo.commit_main("tick")
    repo.tag_prompt(2)
    repo.push_prompt(2)


def test_rewind_with_broken_remote_changes_nothing(any_repo, tamper):     # Review Focus 1
    _second_prompt(any_repo)
    tamper.break_remote()
    head, tags = any_repo.head(), any_repo._tags()
    with pytest.raises(GitError, match="push"):
        any_repo.rewind()
    assert any_repo.head() == head and any_repo._tags() == tags
    assert any_repo.live_prompts() == [1, 2] and any_repo.next_prompt() == 3
    assert any_repo.is_clean()
    assert (any_repo.main / "state.yaml").read_text(encoding="utf-8") == "date: 110-01-01\n"
    tamper.restore_remote()                                # Undo works once the remote is back
    assert any_repo.rewind().number == 2
    assert any_repo.live_prompts() == [1] and any_repo.guard().ok


def test_push_with_broken_remote_fails_and_keeps_the_commit(any_repo, tamper):
    write_text(any_repo.main / "state.yaml", "date: 110-01-01\n")
    any_repo.commit_main("tick")
    any_repo.tag_prompt(2)
    tamper.break_remote()
    head, tags = any_repo.head(), any_repo._tags()
    with pytest.raises(GitError, match="push"):
        any_repo.push_prompt(2)
    assert any_repo.head() == head and any_repo._tags() == tags and any_repo.is_clean()
    tamper.restore_remote()
    any_repo.push_prompt(2)
    assert any_repo.guard().ok


def test_rewind_with_rejected_push_changes_nothing_on_either_side(any_repo, tamper):
    _second_prompt(any_repo)
    tamper.advance_remote()                                # someone else pushed: the lease is stale
    head, tags = any_repo.head(), any_repo._tags()
    with pytest.raises(GitError, match="push"):
        any_repo.rewind()
    assert any_repo.head() == head and any_repo._tags() == tags and any_repo.is_clean()
    any_repo.fetch()
    assert any_repo._tags() == tags                        # no rewound/ tag reached the remote


def test_guard_resets_unfinished_work_in_the_one_tree(any_repo):
    write_text(any_repo.main / "current.md", "half\n")
    g = any_repo.guard()
    assert g.ok and g.abandoned.startswith("abandoned/")
    assert any_repo.changed_paths("P-0001") == []
