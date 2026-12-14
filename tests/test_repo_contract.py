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
    assert any_repo.is_clean() and any_repo.is_clean(agent=True)
    assert (any_repo.agent / "world.yaml").exists()
    write_text(any_repo.main / "dirty.txt", "x")
    assert not any_repo.is_clean() and any_repo.is_clean(agent=True)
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


@pytest.mark.parametrize("under", ["knowledge", "."])
def test_restore_tree_replaces_subtree_and_commits(any_repo, under):
    w = any_repo.main
    base = any_repo.head()
    write_text(w / "knowledge" / "new.md", "x\n")
    sha = any_repo.commit_main("add new")
    assert "knowledge/new.md" in any_repo.commit_diff(sha, ["knowledge"])
    assert any_repo.commit_diff(sha, ["chronicle"]) == ""
    assert any_repo.commit_diff(sha, []) == ""
    head = any_repo.restore_tree(base, under, "reset")
    assert head is not None and not (w / "knowledge" / "new.md").exists()
    assert (w / "knowledge" / "lands.md").exists()
    assert any_repo.commit_count(f"{base}..HEAD") == 2
    assert any_repo.is_clean()
    assert any_repo.restore_tree(base, under, "again") is None


def test_commit_diff_of_first_commit_raises_git_error(any_repo):
    with pytest.raises(GitError):
        any_repo.commit_diff(any_repo.head("P-0001"), ["world.yaml"])


def test_restore_tree_missing_path_raises_git_error(any_repo):
    with pytest.raises(GitError):
        any_repo.restore_tree("P-0001", "no-such-folder", "x")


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
    other = type(any_repo)(any_repo.main, any_repo.agent)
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


def test_agent_folder_must_be_own_worktree(any_repo):
    bad = type(any_repo)(any_repo.main, any_repo.main / "not-a-worktree")
    (any_repo.main / "not-a-worktree").mkdir()
    with pytest.raises(GitError):
        bad.start_call("x")


def test_call_cycle(any_repo):
    repo = any_repo
    base = repo.start_call("T1-1-factions")
    assert base == repo.head()
    write_text(repo.agent / "factions" / "new.md", "x")
    (repo.agent / "knowledge" / "lands.md").unlink()
    assert repo.commit_call("factions call")
    assert sorted(repo.changed_files("T1-1-factions")) == ["factions/new.md", "knowledge/lands.md"]
    assert not (repo.main / "factions" / "new.md").exists()      # master untouched until merge
    sha = repo.merge_call("T1-1-factions", "[testia] T1 | Factions: x")
    repo.finish_call("T1-1-factions")
    assert sha == repo.head() and (repo.main / "factions" / "new.md").exists()
    assert not (repo.main / "knowledge" / "lands.md").exists() and repo.call_branches() == []


def test_commit_call_returns_none_when_nothing_changed(any_repo):
    any_repo.start_call("c1")
    assert any_repo.commit_call("nothing") is None
    assert any_repo.call_branches() == ["c1"]


def test_partial_merge_and_moved_master(any_repo):
    repo = any_repo
    repo.start_call("T1-2-economy")
    write_text(repo.agent / "economy" / "a.md", "a")
    write_text(repo.agent / "economy" / "b.md", "b")
    repo.commit_call("eco")
    repo.merge_call("T1-2-economy", "s", only=["economy/a.md"])
    assert (repo.main / "economy" / "a.md").exists() and not (repo.main / "economy" / "b.md").exists()
    repo.finish_call("T1-2-economy")
    repo.start_call("T1-3-culture")
    write_text(repo.agent / "culture" / "c.md", "c")
    repo.commit_call("c")
    write_text(repo.main / "state.yaml", "date: 101-01-01\n")
    repo.commit_main("moved")
    with pytest.raises(GitError):
        repo.merge_call("T1-3-culture", "s")


def test_file_becomes_directory_and_only_with_deletion(any_repo):
    repo = any_repo
    repo.start_call("c1")
    (repo.agent / "world_notes.md").unlink()
    write_text(repo.agent / "world_notes.md" / "y.md", "y")
    write_text(repo.agent / "other.md", "o")
    repo.commit_call("swap")
    assert repo.merge_call("c1", "s")
    assert (repo.main / "world_notes.md" / "y.md").exists()
    repo.finish_call("c1")
    repo.start_call("c2")
    (repo.agent / "knowledge" / "lands.md").unlink()
    write_text(repo.agent / "factions" / "z.md", "z")
    repo.commit_call("c2")
    repo.merge_call("c2", "s", only=["knowledge/lands.md"])
    assert not (repo.main / "knowledge" / "lands.md").exists()
    assert not (repo.main / "factions" / "z.md").exists()


def test_merge_removes_directories_left_empty(any_repo):
    repo = any_repo
    repo.start_call("c1")
    (repo.agent / "chronicle" / "P-0001-100-01-01.md").unlink()
    repo.commit_call("drop")
    repo.merge_call("c1", "s")
    assert not (repo.main / "chronicle").exists()


def test_merge_with_under_and_only_is_relative_to_under(any_repo):
    repo = any_repo
    repo.start_call("c1")
    write_text(repo.agent / "factions" / "a.md", "a")
    write_text(repo.agent / "factions" / "b.md", "b")
    write_text(repo.agent / "canon" / "c.md", "c")
    repo.commit_call("three")
    assert repo.merge_call("c1", "s", only=["a.md"], under="factions")
    assert (repo.main / "factions" / "a.md").exists()
    assert not (repo.main / "factions" / "b.md").exists() and not (repo.main / "canon" / "c.md").exists()


def test_merge_with_no_matching_change_returns_none(any_repo):
    repo = any_repo
    repo.start_call("c1")
    write_text(repo.agent / "factions" / "a.md", "a")
    repo.commit_call("one")
    head = repo.head()
    assert repo.merge_call("c1", "s", only=["factions/zzz.md"]) is None
    assert repo.head() == head


def test_start_call_cleans_leftovers(any_repo):
    repo = any_repo
    repo.start_call("T1-1-factions")
    write_text(repo.agent / "factions" / "junk.md", "x")
    repo.start_call("T1-1-factions")
    assert not (repo.agent / "factions" / "junk.md").exists()


def test_changed_files_returns_unicode_and_space_paths_unquoted(any_repo):
    path = "Карта мира/Северный берег.md"
    any_repo.start_call("c1")
    write_text(any_repo.agent / path, "берег\n")
    any_repo.commit_call("unicode")
    assert any_repo.changed_files("c1") == [path]
    assert any_repo.changed_files("c1", under="Карта мира") == ["Северный берег.md"]


def test_changed_outside_lists_paths_beyond_under(any_repo):
    any_repo.start_call("c1")
    write_text(any_repo.agent / "factions" / "a.md", "a")
    write_text(any_repo.agent / "canon" / "c.md", "c")
    any_repo.commit_call("two")
    assert any_repo.changed_outside("c1", "factions") == ["canon/c.md"]
    assert any_repo.changed_outside("c1", "factions/") == ["canon/c.md"]


def test_second_instance_sees_call_branches(any_repo):
    any_repo.start_call("c1")
    write_text(any_repo.agent / "factions" / "a.md", "a")
    any_repo.commit_call("one")
    other = type(any_repo)(any_repo.main, any_repo.agent)
    assert other.call_branches() == ["c1"]
    assert other.changed_files("c1") == ["factions/a.md"]


def test_is_clean_agent_after_commit_call(any_repo):
    repo = any_repo
    repo.start_call("c1")
    assert repo.is_clean(agent=True)
    write_text(repo.agent / "factions" / "a.md", "a")
    assert not repo.is_clean(agent=True)
    repo.commit_call("one")
    assert repo.is_clean(agent=True)
    repo.finish_call("c1")
    assert repo.is_clean(agent=True)
    assert not (repo.agent / "factions" / "a.md").exists()


def test_history_text_includes_call_refs(any_repo):
    any_repo.start_call("c1")
    write_text(any_repo.agent / "factions" / "a.md", "unique-call-line\n")
    any_repo.commit_call("call subject")
    text = any_repo.history_text()
    assert "call subject" in text and "unique-call-line" in text


def test_uncommitted_agent_edit_is_invisible_to_changed_files(any_repo):
    repo = any_repo
    repo.start_call("c1")
    write_text(repo.agent / "factions" / "a.md", "a")
    assert repo.changed_files("c1") == [] and repo.changed_outside("c1", "canon") == []
    assert repo.merge_call("c1", "s") is None
    repo.commit_call("one")
    assert repo.changed_files("c1") == ["factions/a.md"]


def test_merge_writes_selected_files_into_main_and_ignores_other_dirty_files(any_repo):
    repo = any_repo
    notes = repo.show("P-0001", "world_notes.md")
    repo.start_call("c1")
    write_text(repo.agent / "factions" / "new.md", "new\n")
    repo.commit_call("one")
    write_text(repo.main / "junk.txt", "junk\n")
    write_text(repo.main / "world_notes.md", "edited\n")
    sha = repo.merge_call("c1", "s")
    assert (repo.main / "factions" / "new.md").read_text(encoding="utf-8") == "new\n"
    assert repo.show(sha, "factions/new.md") == "new\n"
    assert repo.show(sha, "junk.txt") is None and repo.show(sha, "world_notes.md") == notes
    assert (repo.main / "junk.txt").exists()
    assert (repo.main / "world_notes.md").read_text(encoding="utf-8") == "edited\n"
    assert not repo.is_clean()


def test_history_text_omits_finished_call_commits(any_repo):
    any_repo.start_call("c1")
    write_text(any_repo.agent / "factions" / "a.md", "orphan-call-line\n")
    any_repo.commit_call("orphan subject")
    any_repo.finish_call("c1")
    text = any_repo.history_text()
    assert "orphan-call-line" not in text and "orphan subject" not in text


def test_guard_abandons_unfinished_work(any_repo):
    repo = any_repo
    assert repo.guard() == GuardResult(True, None, None)
    repo.start_call("T2-1-factions")
    write_text(repo.main / "state.yaml", "date: 105-01-01\n")
    repo.commit_main("tick")
    write_text(repo.main / "current.md", "Current as of 105-01-01.\n")
    g = repo.guard()
    assert g.ok and g.abandoned.startswith("abandoned/") and repo.call_branches() == []
    assert g.abandoned in repo._tags()
    assert repo.head() == repo.head("P-0001")
    assert repo.is_clean() and repo.is_clean(agent=True)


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
