"""Git layer: the only module that runs git, on one working tree per world (spec §5.1, §8.1, §8.7)."""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("chronicler.git")
IDENTITY_NAME = "Chronicler"
IDENTITY_EMAIL = "chronicler@local"
_PROMPT_TAG = re.compile(r"^P-(\d{4})$")
_REWOUND_TAG = re.compile(r"^rewound/P-(\d{4})$")


_SCRUBBED_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_OBJECT_DIRECTORY",
                 "GIT_COMMON_DIR")


class GitError(Exception):
    pass


class LockError(Exception):
    pass


@dataclass(frozen=True)
class GuardResult:
    ok: bool
    abandoned: str | None
    blocked: str | None


@dataclass(frozen=True)
class RewindResult:
    number: int
    back_to: str
    commits: int


def _git(cwd, *args, env_overrides=None, check=True, input=None) -> str:
    env = {k: v for k, v in os.environ.items() if k not in _SCRUBBED_ENV}
    env.update({
        "GIT_AUTHOR_NAME": IDENTITY_NAME, "GIT_COMMITTER_NAME": IDENTITY_NAME,
        "GIT_AUTHOR_EMAIL": IDENTITY_EMAIL, "GIT_COMMITTER_EMAIL": IDENTITY_EMAIL,
    })
    if env_overrides:
        env.update(env_overrides)
    cmd = ["git", "-c", f"user.name={IDENTITY_NAME}", "-c", f"user.email={IDENTITY_EMAIL}",
           "-c", "core.quotepath=false", "-c", "commit.gpgsign=false",
           "-c", "core.autocrlf=false", *map(str, args)]
    flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {}
    p = subprocess.run(cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", input=input, **flags)
    if check and p.returncode != 0:
        logger.error("git %s failed (%s): %s", " ".join(map(str, args)), p.returncode, p.stderr.strip())
        raise GitError(f"git {' '.join(map(str, args))} failed ({p.returncode}): {p.stderr.strip()}")
    return p.stdout


def _nul_list(out: str) -> list[str]:
    return [x for x in out.split("\0") if x]


class Repo:
    def __init__(self, main: Path, branch: str = "master", remote: str = "origin"):
        self.main = Path(main).absolute()
        self.branch = branch
        self.remote = remote
        self._lock_depth = 0

    @classmethod
    def init(cls, main: Path, branch: str = "master") -> "Repo":
        main = Path(main)
        main.mkdir(parents=True, exist_ok=True)
        _git(main, "init", "-q", "-b", branch)
        _git(main, "config", "core.autocrlf", "false")
        r = cls(main, branch)
        r.local_dir
        return r

    def has_remote(self) -> bool:
        return self.remote in self._m("remote").split()

    def show(self, ref: str, path: str) -> str | None:
        spec = f"{ref}:{path}"
        if not self._m("rev-parse", "--verify", "-q", spec, check=False).strip():
            return None
        return self._m("show", spec)

    def tag_date(self, tag: str) -> str:
        return self._m("log", "-1", "--format=%cd", "--date=format:%Y-%m-%d",
                       f"refs/tags/{tag}^{{commit}}").strip()

    # ---- plumbing -------------------------------------------------------
    def _m(self, *args, **kw) -> str:
        return _git(self.main, *args, **kw)

    @property
    def local_dir(self) -> Path:
        d = self.main / ".git" / "chronicler"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @property
    def _lock_path(self) -> Path:
        return self.main / ".git" / "chronicler" / "lock"

    def lock_info(self) -> str | None:
        """The text of the lock file when one exists; the lock is not taken."""
        try:
            return self._lock_path.read_text(encoding="utf-8", errors="replace")
        except FileNotFoundError:
            return None
        except OSError:
            return ""

    @contextmanager
    def lock(self):
        if self._lock_depth:
            self._lock_depth += 1
            try:
                yield
            finally:
                self._lock_depth -= 1
            return
        self.local_dir
        path = self._lock_path
        try:
            fd = os.open(str(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            info = " ".join((self.lock_info() or "").split())
            raise LockError(
                f"lock file {path} exists ({info or 'no pid/timestamp recorded'}); another Chronicler "
                f"process may hold it. If no Chronicler process is running, delete the file.") from None
        try:
            stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
            os.write(fd, f"pid={os.getpid()}\ncreated={stamp}\n".encode("utf-8"))
        finally:
            os.close(fd)
        self._lock_depth = 1
        try:
            yield
        finally:
            self._lock_depth = 0
            try:
                path.unlink()
            except FileNotFoundError:
                pass

    def head(self, ref: str | None = None) -> str:
        return self._m("rev-parse", f"{ref or 'HEAD'}^{{commit}}").strip()

    def _dirty(self) -> bool:
        return bool(self._m("status", "--porcelain").strip())

    def subjects(self, rev_range: str = "HEAD") -> list[str]:
        """Commit subjects, newest first: one ref (it and its ancestors) or `a..b`."""
        return self._m("log", "--format=%s", rev_range).splitlines()

    def last_subject(self) -> str:
        return self._m("log", "-1", "--format=%s").strip()

    def is_clean(self) -> bool:
        return not self._dirty()

    def commit_count(self, rev_range: str) -> int:
        return int(self._m("rev-list", "--count", rev_range).strip())

    def history_text(self) -> str:
        """Subjects, bodies and patches of every commit on every ref."""
        return self._m("log", "-p", "--format=%s%n%b", "--all")

    def changed_paths(self, ref: str) -> list[str]:
        """Sorted paths that differ between the working tree and `ref`, untracked and deleted included."""
        # A scratch index: the real one says nothing about the tree, only about what was last staged.
        with tempfile.TemporaryDirectory(dir=self.local_dir) as tmp:
            env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
            self._m("read-tree", ref, env_overrides=env)
            self._m("add", "-A", env_overrides=env)
            out = self._m("diff", "--cached", "--name-only", "--no-renames", "-z", ref, env_overrides=env)
        return sorted(_nul_list(out))

    # ---- main folder ----------------------------------------------------
    def commit_main(self, subject: str) -> str | None:
        if not self._dirty():   # one query instead of add + diff when nothing changed
            return None
        self._m("add", "-A")
        if not self._m("diff", "--cached", "--name-only").strip():
            return None
        self._m("commit", "-q", "-m", subject)
        return self.head()

    def commit_diff(self, sha: str, paths: list[str]) -> str:
        if not paths:
            return ""
        return self._m("diff", "--no-renames", f"{sha}^", sha, "--", *paths)

    def reset_main(self, ref: str) -> None:
        self._m("reset", "--hard", "-q", ref)
        self._m("clean", "-fdq")

    # ---- tags and remote ------------------------------------------------
    def _tags(self) -> list[str]:
        return self._m("tag", "--list").split()

    def live_prompts(self) -> list[int]:
        return sorted(int(m.group(1)) for t in self._tags() if (m := _PROMPT_TAG.match(t)))

    def next_prompt(self) -> int:
        nums = [0]
        for t in self._tags():
            m = _PROMPT_TAG.match(t) or _REWOUND_TAG.match(t)
            if m:
                nums.append(int(m.group(1)))
        return max(nums) + 1

    def tag_prompt(self, n: int) -> None:
        self._m("tag", f"P-{n:04d}")

    def push_prompt(self, n: int) -> None:
        if not self.has_remote():
            return
        self._m("push", "-q", "-u", self.remote, self.branch)
        self._m("push", "-q", self.remote, f"refs/tags/P-{n:04d}")

    def fetch(self) -> None:
        if not self.has_remote():
            return
        # Branches are pruned; tags are only added, so local-only tags (never reused numbers) survive.
        self._m("fetch", "-q", "--prune", "--tags", self.remote)

    # ---- guard ----------------------------------------------------------
    def _foreign_commits(self, base: str) -> list[str]:
        out = self._m("log", "--format=%H %ce", f"{base}..HEAD")
        foreign = []
        for line in out.splitlines():
            sha, _, email = line.partition(" ")
            if email.strip() != IDENTITY_EMAIL:
                foreign.append(sha)
        return foreign

    def guard(self) -> GuardResult:
        try:
            self.fetch()
        except GitError as e:
            return GuardResult(False, None, f"fetch failed: {e}")
        abandoned = None
        live = self.live_prompts()
        if live:
            tag = f"P-{live[-1]:04d}"
            if self._dirty() or self.head() != self.head(tag):
                foreign = self._foreign_commits(tag)
                if foreign:
                    return GuardResult(False, None, "commits not made by the Chronicler: "
                                       + ", ".join(foreign))
                self.commit_main("Chronicler: unfinished work")
                abandoned = f"abandoned/{self.head()[:8]}"
                self._m("tag", abandoned)
                self.reset_main(tag)
        if not self.has_remote():
            return GuardResult(True, abandoned, None)
        remote = self._m("rev-parse", "--verify", "-q",
                         f"{self.remote}/{self.branch}^{{commit}}", check=False).strip()
        if not remote:
            return GuardResult(False, abandoned, f"remote branch {self.remote}/{self.branch} not found; "
                               "push the first prompt before running")
        if remote != self.head():
            return GuardResult(False, abandoned,
                               f"{self.branch} differs from {self.remote}/{self.branch}")
        return GuardResult(True, abandoned, None)

    # ---- rewind ---------------------------------------------------------
    def rewind(self) -> RewindResult:
        live = self.live_prompts()
        if len(live) < 2:
            raise GitError("nothing to rewind: only Genesis remains")
        target, previous = f"P-{live[-1]:04d}", f"P-{live[-2]:04d}"
        foreign = self._foreign_commits(previous)
        if foreign:
            raise GitError("commits not made by the Chronicler: " + ", ".join(foreign))
        commits = int(self._m("rev-list", "--count", f"{previous}..HEAD").strip())
        rewound = f"rewound/{target}"
        tagged = self.head(target)
        self._m("tag", rewound)
        self._m("tag", "-d", target)
        if self.has_remote():
            try:
                # One atomic push, made before master moves: a failure leaves both sides as they were.
                self._m("push", "-q", "--atomic", f"--force-with-lease={self.branch}", self.remote,
                        f":refs/tags/{target}", f"refs/tags/{rewound}",
                        f"{self.head(previous)}:refs/heads/{self.branch}")
            except GitError:
                self._m("tag", "-d", rewound)
                self._m("tag", target, tagged)
                raise
        self.reset_main(previous)
        return RewindResult(live[-1], previous, commits)
