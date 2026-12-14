"""Builds the genesis repository on either backend, so tests and contract checks share one setup."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from src.gitops import Repo
from src.textio import write_text


def build_genesis_repo(repo_cls: type[Repo], world: Path, tmp_path: Path, with_remote: bool = True,
                       main: Path | None = None) -> Repo:
    """A repo with the world committed as `genesis`, tagged P-0001 and pushed."""
    main = main or tmp_path / "main"
    if repo_cls is Repo:
        if with_remote:
            remote = tmp_path / "remote.git"
            subprocess.run(["git", "init", "-q", "--bare", "-b", "master", str(remote)], check=True)
            subprocess.run(["git", "clone", "-q", str(remote), str(main)], check=True)
            subprocess.run(["git", "config", "core.autocrlf", "false"], cwd=main, check=True)
            r = Repo(main)
        else:
            r = Repo.init(main)
    else:
        from tests.fake_repo import FakeRepo
        assert repo_cls is FakeRepo, repo_cls
        r = FakeRepo.init(main, with_remote=with_remote)
    shutil.copytree(world, main, dirs_exist_ok=True)
    r.commit_main("genesis")
    r.tag_prompt(1)
    r.push_prompt(1)
    return r


class Tamper:
    """Things a user or a broken network does to the repository, on either backend."""

    def __init__(self, repo: Repo, tmp_path: Path):
        self.repo = repo
        self.tmp_path = tmp_path

    def _git(self, *args: str, cwd: Path | None = None) -> None:
        subprocess.run(["git", *args], cwd=cwd or self.repo.main, check=True)

    def add_foreign_commit(self, path: str, text: str) -> str:
        """A commit on the main branch that the Chronicler did not make; returns its sha."""
        if hasattr(self.repo, "add_foreign_commit"):
            return self.repo.add_foreign_commit(path, text)
        write_text(self.repo.main / path, text)
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "by hand")
        return self.repo.head()

    def drop_remote(self) -> None:
        if hasattr(self.repo, "drop_remote"):
            self.repo.drop_remote()
        else:
            self._git("remote", "remove", self.repo.remote)

    def break_remote(self) -> None:
        """The remote cannot be reached any more."""
        if hasattr(self.repo, "break_remote"):
            self.repo.break_remote()
        else:
            self._git("remote", "set-url", self.repo.remote, str(self.tmp_path / "nowhere.git"))

    def restore_remote(self) -> None:
        """The broken remote can be reached again."""
        if hasattr(self.repo, "restore_remote"):
            self.repo.restore_remote()
        else:
            self._git("remote", "set-url", self.repo.remote, str(self.tmp_path / "remote.git"))

    def advance_remote(self) -> None:
        """A commit on the remote branch that this repository has not fetched."""
        if hasattr(self.repo, "advance_remote"):
            self.repo.advance_remote()
        else:
            bare, branch = self.tmp_path / "remote.git", self.repo.branch
            sha = subprocess.run(["git", "commit-tree", f"{branch}^{{tree}}", "-p", branch, "-m", "elsewhere"],
                                 cwd=bare, check=True, capture_output=True, text=True).stdout.strip()
            self._git("update-ref", f"refs/heads/{branch}", sha, cwd=bare)

    def empty_remote(self) -> None:
        """The remote exists but holds no branch."""
        if hasattr(self.repo, "empty_remote"):
            self.repo.empty_remote()
        else:
            empty = self.tmp_path / "empty.git"
            self._git("init", "-q", "--bare", "-b", "master", str(empty))
            self._git("remote", "set-url", self.repo.remote, str(empty))

    def interrupt_rewind(self, n: int) -> None:
        """What a rewind of P-n leaves when the process dies between its local tags and the push."""
        if hasattr(self.repo, "interrupt_rewind"):
            self.repo.interrupt_rewind(n)
        else:
            self._git("tag", f"rewound/P-{n:04d}")
            self._git("tag", "-d", f"P-{n:04d}")
