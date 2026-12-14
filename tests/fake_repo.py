"""In-memory stand-in for gitops.Repo: same behavior, no git, no subprocesses (plan 10).

Files of the main and agent folders live on disk as usual; commits, branches and tags live in a model
kept in a registry keyed by the main folder, so two FakeRepo objects on one folder share history.
"""
from __future__ import annotations

import difflib
import hashlib
import os
import shutil
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path

from chronicler.gitops import IDENTITY_EMAIL, GitError, GuardResult, Repo, RewindResult
from chronicler.textio import write_text


@dataclass(frozen=True)
class _Commit:
    sha: str
    parent: str | None
    message: str
    email: str
    tree: dict[str, bytes]
    date: str

    @property
    def subject(self) -> str:
        return self.message.split("\n", 1)[0]


@dataclass
class _Remote:
    commits: dict[str, _Commit] = field(default_factory=dict)
    refs: dict[str, str] = field(default_factory=dict)
    tags: dict[str, str] = field(default_factory=dict)
    broken: bool = False                                      # unreachable: fetch fails


@dataclass
class _Model:
    commits: dict[str, _Commit] = field(default_factory=dict)
    refs: dict[str, str] = field(default_factory=dict)        # branches, call/<name>, <remote>/<branch>
    tags: dict[str, str] = field(default_factory=dict)
    remote: _Remote | None = None
    agent_call: str | None = None                             # call branch the agent folder is on


_MODELS: dict[Path, _Model] = {}


def _under(path: str, under: str) -> bool:
    return under in ("", ".") or path == under or path.startswith(under.rstrip("/") + "/")


def _read_tree(folder: Path) -> dict[str, bytes]:
    """Every file under `folder` except the top-level .git, keyed by POSIX relative path."""
    tree: dict[str, bytes] = {}
    if not folder.exists():
        return tree
    for root, dirs, files in os.walk(folder):
        if Path(root) == folder:
            dirs[:] = [d for d in dirs if d != ".git"]
            files = [f for f in files if f != ".git"]
        for f in files:
            p = Path(root) / f
            tree[p.relative_to(folder).as_posix()] = p.read_bytes()
    return tree


def _prune_empty_dirs(folder: Path, keep_root: bool = True) -> None:
    for root, dirs, _ in os.walk(folder, topdown=False):
        p = Path(root)
        if p == folder and keep_root:
            continue
        if ".git" in p.relative_to(folder).parts[:1]:
            continue
        if not any(p.iterdir()):
            p.rmdir()


def _write_tree_partial(folder: Path, files: dict[str, bytes]) -> None:
    """Write `files` into `folder` without touching anything else (a checkout of some paths)."""
    for path, data in files.items():
        p = folder / path
        if p.is_dir():                      # a directory where a file belongs
            shutil.rmtree(p)
        elif p.exists() and p.read_bytes() == data:
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)


def _write_tree(folder: Path, tree: dict[str, bytes]) -> None:
    """Make `folder` hold exactly `tree` (the top-level .git is left alone)."""
    folder.mkdir(parents=True, exist_ok=True)
    for path in set(_read_tree(folder)) - set(tree):
        (folder / path).unlink()
    _prune_empty_dirs(folder)
    _write_tree_partial(folder, tree)


def _text(data: bytes) -> list[str]:
    lines = data.decode("utf-8", errors="replace").split("\n")      # only \n ends a line, as in git
    return [line + "\n" for line in lines[:-1]] + ([lines[-1]] if lines[-1] else [])


def _diff_trees(old: dict[str, bytes], new: dict[str, bytes], under: list[str] | None = None) -> str:
    out: list[str] = []
    for path in sorted(set(old) | set(new)):
        if under is not None and not any(_under(path, u.strip("/") or ".") for u in under):
            continue
        a, b = old.get(path), new.get(path)
        if a == b:
            continue
        out.append(f"diff --git a/{path} b/{path}\n")
        lines = list(difflib.unified_diff(
            _text(a or b""), _text(b or b""),
            fromfile="/dev/null" if a is None else f"a/{path}",
            tofile="/dev/null" if b is None else f"b/{path}"))
        out.extend(line if line.endswith("\n") else line + "\n" for line in lines)
    return "".join(out)


class FakeRepo(Repo):
    """gitops.Repo without git. Methods that only use Python are inherited; the rest are overridden."""

    @property
    def _model(self) -> _Model:
        return _MODELS.setdefault(self.main.resolve(), _Model())

    @classmethod
    def init(cls, main: Path, agent: Path, branch: str = "master", with_remote: bool = False) -> "FakeRepo":
        main = Path(main)
        main.mkdir(parents=True, exist_ok=True)
        (main / ".git").mkdir(exist_ok=True)
        model = _Model(remote=_Remote() if with_remote else None)
        _MODELS[main.resolve()] = model
        r = cls(main, agent, branch)
        r.local_dir
        return r

    @staticmethod
    def reset_all() -> None:
        _MODELS.clear()

    def add_foreign_commit(self, path: str, text: str) -> str:
        """Tamper helper: a commit on the main branch by someone other than the Chronicler."""
        write_text(self.main / path, text)
        tree = _read_tree(self.main)
        c = self._new_commit("by hand", tree, self._model.refs.get(self.branch))
        c = replace(c, email="tester@example.com")
        self._model.commits[c.sha] = c
        self._model.refs[self.branch] = c.sha
        return c.sha

    def drop_remote(self) -> None:
        m = self._model
        m.remote = None
        m.refs.pop(f"{self.remote}/{self.branch}", None)

    def break_remote(self) -> None:
        self._model.remote.broken = True

    def empty_remote(self) -> None:
        self._model.remote = _Remote()

    def attach_remote(self) -> None:
        if self._model.remote is None:
            self._model.remote = _Remote()

    # ---- safety net: anything that would run git fails loudly ------------
    def _m(self, *args, **kw):
        raise AssertionError("FakeRepo must not run git")

    def _a(self, *args, **kw):
        raise AssertionError("FakeRepo must not run git")

    def _commit_all(self, cwd, message):
        raise AssertionError("FakeRepo must not run git")

    # ---- model helpers ---------------------------------------------------
    def _resolve(self, ref: str | None) -> _Commit:
        m = self._model
        ref = ref or "HEAD"
        name = self.branch if ref == "HEAD" else ref
        sha = m.refs.get(name) or m.tags.get(name)
        if sha is None and len(ref) >= 4 and all(c in "0123456789abcdef" for c in ref):
            matches = [c for c in m.commits if c.startswith(ref)]
            if len(matches) == 1:
                sha = matches[0]
        if sha is None:
            raise GitError(f"git rev-parse {ref}^{{commit}} failed (128): unknown revision {ref}")
        return m.commits[sha]

    def _chain(self, c: _Commit | None) -> list[_Commit]:
        out = []
        while c is not None:
            out.append(c)
            c = self._model.commits[c.parent] if c.parent else None
        return out

    def _range(self, rev_range: str) -> list[_Commit]:
        if ".." in rev_range:
            a, _, b = rev_range.partition("..")
            hidden = {c.sha for c in self._chain(self._resolve(a))}
            return [c for c in self._chain(self._resolve(b or "HEAD")) if c.sha not in hidden]
        return self._chain(self._resolve(rev_range))

    def _head_tree(self) -> dict[str, bytes]:
        sha = self._model.refs.get(self.branch)
        return self._model.commits[sha].tree if sha else {}

    def _agent_tree(self) -> dict[str, bytes]:
        call = self._model.agent_call
        sha = self._model.refs.get(self._call_ref(call)) if call else None
        if sha is None:
            return self._head_tree()
        return self._model.commits[sha].tree

    def _new_commit(self, message: str, tree: dict[str, bytes], parent: str | None) -> _Commit:
        m = self._model
        digest = hashlib.sha1(repr(sorted(tree.items())).encode("utf-8")).hexdigest()
        sha = hashlib.sha1(repr((parent, message, digest, len(m.commits))).encode("utf-8")).hexdigest()
        c = _Commit(sha, parent, message, IDENTITY_EMAIL, dict(tree),
                    datetime.now().astimezone().strftime("%Y-%m-%d"))
        m.commits[sha] = c
        return c

    # ---- queries ---------------------------------------------------------
    def has_remote(self) -> bool:
        return self._model.remote is not None

    def head(self, ref: str | None = None) -> str:
        return self._resolve(ref).sha

    def show(self, ref: str, path: str) -> str | None:
        try:
            c = self._resolve(ref)
        except GitError:
            return None                      # git rev-parse --verify -q finds nothing
        data = c.tree.get(path)
        return None if data is None else data.decode("utf-8", errors="replace")

    def tag_date(self, tag: str) -> str:
        return self._resolve(tag).date

    def _dirty(self, cwd) -> bool:
        cwd = Path(cwd)
        expected = self._agent_tree() if cwd.resolve() == self.agent.resolve() else self._head_tree()
        return _read_tree(cwd) != expected

    def subjects(self, rev_range: str = "HEAD") -> list[str]:
        return [c.subject for c in self._range(rev_range)]

    def last_subject(self) -> str:
        return self._resolve("HEAD").subject

    def is_clean(self, agent: bool = False) -> bool:
        return not self._dirty(self.agent if agent else self.main)

    def commit_count(self, rev_range: str) -> int:
        return len(self._range(rev_range))

    def history_text(self) -> str:
        m = self._model
        reachable = {c.sha for sha in [*m.refs.values(), *m.tags.values()] for c in self._chain(m.commits[sha])}
        parts = []
        for c in reversed([c for c in m.commits.values() if c.sha in reachable]):   # like log --all
            parent = m.commits[c.parent].tree if c.parent else {}
            parts.append(f"{c.message}\n\n{_diff_trees(parent, c.tree)}")
        return "".join(parts)

    # ---- main folder -----------------------------------------------------
    def commit_main(self, subject: str) -> str | None:
        tree = _read_tree(self.main)
        if tree == self._head_tree():
            return None
        c = self._new_commit(subject, tree, self._model.refs.get(self.branch))
        self._model.refs[self.branch] = c.sha
        return c.sha

    def commit_diff(self, sha: str, paths: list[str]) -> str:
        if not paths:
            return ""
        c = self._resolve(sha)
        if c.parent is None:
            raise GitError(f"git diff --no-renames {sha}^ {sha} failed (128): unknown revision {sha}^")
        return _diff_trees(self._model.commits[c.parent].tree, c.tree, paths)

    def restore_tree(self, ref: str, under: str, subject: str) -> str | None:
        under = under.strip("/") or "."
        for path in [p for p in _read_tree(self.main) if _under(p, under)]:
            (self.main / path).unlink()
        _prune_empty_dirs(self.main if under == "." else self.main / under, keep_root=under == ".")
        tree = self._resolve(ref).tree
        wanted = {p: d for p, d in tree.items() if _under(p, under)}
        if not wanted and under != ".":
            raise GitError(f"git checkout {ref} -- {under} failed (1): pathspec '{under}' did not match")
        _write_tree_partial(self.main, wanted)
        return self.commit_main(subject)

    def reset_main(self, ref: str) -> None:
        c = self._resolve(ref)
        self._model.refs[self.branch] = c.sha
        _write_tree(self.main, c.tree)

    # ---- agent folder ----------------------------------------------------
    def setup_agent_folder(self) -> None:
        if (self.agent / ".git").exists():
            return
        self.agent.mkdir(parents=True, exist_ok=True)
        (self.agent / ".git").write_text("gitdir: fake\n", encoding="utf-8")
        _write_tree(self.agent, self._head_tree())

    # ---- call branches ---------------------------------------------------
    def _check_agent(self) -> None:
        if not (self.agent / ".git").exists():
            raise GitError(f"agent folder {self.agent} is not its own worktree")

    def start_call(self, name: str) -> str:
        self._check_agent()
        m = self._model
        head = self._resolve(self.branch)
        m.refs[self._call_ref(name)] = head.sha
        m.agent_call = name
        _write_tree(self.agent, head.tree)
        return head.sha

    def commit_call(self, message: str) -> str | None:
        m = self._model
        if m.agent_call is None:       # the app never commits while parked; real git would commit on a detached HEAD
            raise GitError("commit_call while the agent folder is parked")
        ref = self._call_ref(m.agent_call)
        tip = m.commits[m.refs[ref]]
        tree = _read_tree(self.agent)
        if tree == tip.tree:
            return None
        c = self._new_commit(message, tree, tip.sha)
        m.refs[ref] = c.sha
        return c.sha

    def _diff(self, name: str) -> list[tuple[str, str]]:
        """Committed differences between the branch and the call branch; never reads the agent folder."""
        old = self._resolve(self.branch).tree
        new = self._resolve(self._call_ref(name)).tree
        return [("A" if p not in old else "D" if p not in new else "M", p)
                for p in sorted(set(old) | set(new)) if old.get(p) != new.get(p)]

    def merge_call(self, name: str, subject: str, only: list[str] | None = None,
                   under: str | None = None) -> str | None:
        head = self._resolve(self.branch)
        tip = self._resolve(self._call_ref(name))
        if head.sha not in {c.sha for c in self._chain(tip)}:
            raise GitError(f"{self.branch} moved since start_call({name!r})")
        changes = self._diff(name)
        if under is not None:
            pre = self._prefix(under)
            changes = [(s, p) for s, p in changes if p.startswith(pre)]
            if only is not None:
                only = [pre + o for o in only]
        if only is not None:
            changes = [(s, p) for s, p in changes if p in set(only)]
        tree = dict(head.tree)
        for path in [p for s, p in changes if s == "D"]:   # deletions first: a file may become a directory
            del tree[path]
            (self.main / path).unlink(missing_ok=True)
            for parent in Path(path).parents:               # git rm leaves no empty directory behind
                d = self.main / parent
                if parent == Path(".") or any(d.iterdir()):
                    break
                d.rmdir()
        added = {p: tip.tree[p] for s, p in changes if s != "D"}
        tree.update(added)
        _write_tree_partial(self.main, added)
        if tree == head.tree:
            return None
        c = self._new_commit(subject, tree, head.sha)
        self._model.refs[self.branch] = c.sha
        return c.sha

    def _park_agent(self) -> None:
        self._check_agent()
        _write_tree(self.agent, self._head_tree())
        self._model.agent_call = None

    def finish_call(self, name: str) -> None:
        self._park_agent()
        self._model.refs.pop(self._call_ref(name), None)

    def call_branches(self) -> list[str]:
        return sorted(r[len("call/"):] for r in self._model.refs if r.startswith("call/"))

    # ---- tags and remote -------------------------------------------------
    def _tags(self) -> list[str]:
        return sorted(self._model.tags)

    def tag_prompt(self, n: int) -> None:
        name = f"P-{n:04d}"
        if name in self._model.tags:
            raise GitError(f"git tag {name} failed (128): tag '{name}' already exists")
        self._model.tags[name] = self._resolve("HEAD").sha

    def _copy_history(self, sha: str, src: dict[str, _Commit], dst: dict[str, _Commit]) -> None:
        c: str | None = sha
        while c is not None and c not in dst:
            dst[c] = src[c]
            c = src[c].parent

    def push_prompt(self, n: int) -> None:
        m = self._model
        if not self.has_remote():
            return
        remote, tag = m.remote, f"P-{n:04d}"
        if tag not in m.tags:
            raise GitError(f"git push failed (1): src refspec refs/tags/{tag} does not match any")
        head = self._resolve(self.branch).sha
        old = remote.refs.get(self.branch)
        if old is not None and old not in {c.sha for c in self._chain(m.commits[head])}:
            raise GitError(f"git push failed (1): ! [rejected] {self.branch} -> {self.branch} (non-fast-forward)")
        for sha in (head, m.tags[tag]):
            self._copy_history(sha, m.commits, remote.commits)
        remote.refs[self.branch] = head
        remote.tags[tag] = m.tags[tag]
        m.refs[f"{self.remote}/{self.branch}"] = head

    def fetch(self) -> None:
        m = self._model
        if m.remote is None:
            return
        if m.remote.broken:
            raise GitError(f"git fetch -q --prune --tags {self.remote} failed (128): "
                           "unable to access the remote repository")
        track = f"{self.remote}/{self.branch}"
        sha = m.remote.refs.get(self.branch)
        if sha is None:
            m.refs.pop(track, None)
        else:
            self._copy_history(sha, m.remote.commits, m.commits)
            m.refs[track] = sha
        for tag, tsha in m.remote.tags.items():
            if tag not in m.tags:
                self._copy_history(tsha, m.remote.commits, m.commits)
                m.tags[tag] = tsha

    # ---- guard and rewind --------------------------------------------------
    def _foreign_commits(self, base: str) -> list[str]:
        return [c.sha for c in self._range(f"{base}..HEAD") if c.email != IDENTITY_EMAIL]

    def guard(self) -> GuardResult:
        m = self._model
        try:
            self.fetch()
        except GitError as e:
            return GuardResult(False, None, f"fetch failed: {e}")
        self._park_agent()
        for b in self.call_branches():
            m.refs.pop(self._call_ref(b), None)
        abandoned = None
        live = self.live_prompts()
        if live:
            tag = f"P-{live[-1]:04d}"
            if self._dirty(self.main) or self.head() != self.head(tag):
                foreign = self._foreign_commits(tag)
                if foreign:
                    return GuardResult(False, None, "commits not made by the Chronicler: "
                                       + ", ".join(foreign))
                self.commit_main("Chronicler: unfinished work")
                abandoned = f"abandoned/{self.head()[:8]}"
                m.tags[abandoned] = self.head()
                self.reset_main(tag)
                self._park_agent()          # a parked agent folder is clean at any branch position
        if not self.has_remote():
            return GuardResult(True, abandoned, None)
        remote = m.refs.get(f"{self.remote}/{self.branch}")
        if not remote:
            return GuardResult(False, abandoned, f"remote branch {self.remote}/{self.branch} not found; "
                               "push the first prompt before running")
        if remote != self.head():
            return GuardResult(False, abandoned,
                               f"{self.branch} differs from {self.remote}/{self.branch}")
        return GuardResult(True, abandoned, None)

    def rewind(self) -> RewindResult:
        m = self._model
        live = self.live_prompts()
        if len(live) < 2:
            raise GitError("nothing to rewind: only Genesis remains")
        target, previous = f"P-{live[-1]:04d}", f"P-{live[-2]:04d}"
        foreign = self._foreign_commits(previous)
        if foreign:
            raise GitError("commits not made by the Chronicler: " + ", ".join(foreign))
        commits = self.commit_count(f"{previous}..HEAD")
        rewound = f"rewound/{target}"
        m.tags[rewound] = self.head()
        del m.tags[target]
        remote = m.remote
        if remote is not None:
            self._copy_history(m.tags[rewound], m.commits, remote.commits)
            remote.tags.pop(target, None)
            remote.tags[rewound] = m.tags[rewound]
        self.reset_main(previous)
        if remote is not None:
            head = self.head()
            self._copy_history(head, m.commits, remote.commits)
            remote.refs[self.branch] = head
            m.refs[f"{self.remote}/{self.branch}"] = head
        return RewindResult(live[-1], previous, commits)
