"""Worlds home: one git repository per world (spec §5.1, §14)."""
from __future__ import annotations

import json
import os
import shutil
import stat
from dataclasses import dataclass
from pathlib import Path

from src.config import Settings
from src.gitops import GitError, Repo
from src.textio import load_yaml

GENESIS_MARKER = "genesis-in-progress"
GENESIS_DEBUG = "genesis-debug.json"   # in the world's .git/chronicler/: the Genesis call log for the Debug view


def read_genesis_debug(local_dir: Path) -> list[dict]:
    """The call log Genesis saved, or an empty list when it is missing (an older world) or unreadable."""
    try:
        data = json.loads((Path(local_dir) / GENESIS_DEBUG).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def world_id(name: str) -> str:
    out, dash = [], False
    for ch in name.lower():
        if ch.isalnum():
            out.append(ch)
            dash = False
        elif not dash:
            out.append("-")
            dash = True
    wid = "".join(out).strip("-")
    if not wid:
        raise ValueError("the world name needs a letter or digit")
    return wid


@dataclass
class WorldEntry:
    id: str
    name: str
    date: str
    changed: str
    blocked: str = ""      # why the world cannot be opened now; empty when nothing blocks it


def _folders(s: Settings) -> list[Path]:
    home = Path(s.worlds_home)
    if not home.is_dir():
        return []
    return sorted(p for p in home.iterdir() if p.is_dir())


def list_worlds(s: Settings) -> list[WorldEntry]:
    entries = []
    for folder in _folders(s):
        if not (folder / ".git").exists():
            continue
        repo = Repo(folder, s.branch, s.remote)
        try:
            live = repo.live_prompts()
            if not live or live[0] != 1:
                continue
            tag = f"P-{live[-1]:04d}"
            text = repo.show(tag, "world.yaml")
            if text is None:   # a world made in the old layout (files under worlds/<id>/) is not listed
                continue
            world = load_yaml(text) or {}
            state = load_yaml(repo.show(tag, "state.yaml") or "") or {}
            lock = repo.lock_info()
            blocked = "" if lock is None else f"locked by another Chronicler process ({' '.join(lock.split())})"
            entries.append(WorldEntry(folder.name, str(world.get("name", folder.name)),
                                      str(state.get("date", "")), repo.tag_date(tag), blocked))
        except GitError:
            continue
    entries.sort(key=lambda w: w.changed, reverse=True)
    return entries


def remove_tree(path: Path) -> None:
    def onerror(func, p, _exc):
        os.chmod(p, stat.S_IWRITE)
        func(p)
    shutil.rmtree(path, onerror=onerror)


def clean_unfinished(s: Settings) -> list[str]:
    done = []
    for folder in _folders(s):
        if (folder / ".git" / "chronicler" / GENESIS_MARKER).exists():
            remove_tree(folder)
            done.append(folder.name)
    return done
