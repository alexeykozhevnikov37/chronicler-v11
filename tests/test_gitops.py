import subprocess

import pytest

from chronicler.gitops import *
from chronicler.textio import write_text


def _git_out(repo, *a):
    return subprocess.run(["git", *a], cwd=repo.main, check=True, capture_output=True, text=True).stdout.strip()


def test_lock_reentrant(repo, repo_cls):
    other = repo_cls(repo.main, repo.agent)
    with repo.lock():
        with repo.lock():
            pass
        assert (repo.local_dir / "lock").exists()
        with pytest.raises(LockError):
            with other.lock():
                pass
    assert not (repo.local_dir / "lock").exists()
    with repo.lock(): pass


@pytest.mark.git
def test_committer_identity_and_blocked_changes_nothing(repo):
    write_text(repo.main / "k.txt", "k"); repo.commit_main("c")
    assert _git_out(repo, "log", "-1", "--format=%ce") == "chronicler@local"
    assert _git_out(repo, "log", "-1", "--format=%ae") == "chronicler@local"
    subprocess.run(["git", "commit", "--allow-empty", "-m", "hand"], cwd=repo.main, check=True)
    head, tags = _git_out(repo, "rev-parse", "HEAD"), _git_out(repo, "tag", "--list")
    assert not repo.guard().ok
    assert _git_out(repo, "rev-parse", "HEAD") == head and _git_out(repo, "tag", "--list") == tags


@pytest.mark.git
def test_agent_folder_must_be_own_worktree(repo, tmp_path):
    bad = Repo(repo.main, repo.main / "not-a-worktree")
    (repo.main / "not-a-worktree").mkdir()
    with pytest.raises(GitError):
        bad.start_call("x")


def _recorded_git(monkeypatch, platform):
    import subprocess
    import sys
    from chronicler import gitops
    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(cmd, 0, "", "")
    monkeypatch.setattr(gitops.subprocess, "run", fake_run)
    monkeypatch.setattr(gitops.subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(sys, "platform", platform)
    gitops._git(".", "status")
    return seen


def test_git_runs_without_a_console_window_on_windows(monkeypatch):
    assert _recorded_git(monkeypatch, "win32")["creationflags"] == 0x08000000


def test_git_has_no_creationflags_elsewhere(monkeypatch):
    assert "creationflags" not in _recorded_git(monkeypatch, "linux")
