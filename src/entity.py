"""Entity files: YAML frontmatter plus a Markdown body (spec §7.1)."""
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .calendar import parse_date
from .config import Limits
from .textio import dump_yaml, load_yaml, read_text

REQUIRED = ("id", "name", "type", "status", "region", "summary", "as_of")
_KEY_ORDER = ("id", "name", "aliases", "type", "status", "region", "summary", "traits",
              "links", "refs", "ongoing", "as_of", "fate")


class EntityError(Exception):
    def __init__(self, path: str, message: str):
        super().__init__(f"{path}: {message}")
        self.path = path
        self.message = message


@dataclass
class Entity:
    id: str
    name: str
    aliases: list = field(default_factory=list)
    type: str = ""
    status: str = "active"
    region: str = ""
    summary: str = ""
    traits: list = field(default_factory=list)
    links: list = field(default_factory=list)
    refs: list = field(default_factory=list)
    ongoing: list = field(default_factory=list)
    as_of: str = ""
    fate: str | None = None
    body: str = ""
    extra: dict = field(default_factory=dict)


def parse_entity(text: str, path: str) -> Entity:
    if text.startswith("﻿"):
        text = text[1:]
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        raise EntityError(path, "missing frontmatter")
    rest = text[4:]
    if rest.startswith("---\n") or rest == "---":
        fm_text, body = "", rest[4:]
    else:
        i = rest.find("\n---\n")
        if i >= 0:
            fm_text, body = rest[:i + 1], rest[i + 5:]
        elif rest.endswith("\n---"):
            fm_text, body = rest[:-3], ""
        else:
            raise EntityError(path, "unterminated frontmatter")
    try:
        data = load_yaml(fm_text)
    except yaml.YAMLError as err:
        raise EntityError(path, f"invalid YAML frontmatter: {err}") from err
    if not isinstance(data, dict):
        raise EntityError(path, "frontmatter is not a mapping")
    known = {k: data.pop(k) for k in _KEY_ORDER if k in data}
    for k in ("aliases", "traits", "links", "refs", "ongoing"):
        if known.get(k) is None:
            known[k] = []
        elif not isinstance(known[k], list):
            raise EntityError(path, f"field '{k}' must be a list")
    known.setdefault("fate", None)
    for k in ("id", "name", "type", "status", "region", "summary", "as_of"):
        known.setdefault(k, "")
        if known[k] is None:
            known[k] = ""
        elif not isinstance(known[k], str):
            known[k] = str(known[k])
    return Entity(body=body, extra={str(k): v for k, v in data.items()}, **known)


def dump_entity(e: Entity) -> str:
    fm = {k: getattr(e, k) for k in _KEY_ORDER if k != "fate"}
    if e.fate is not None:
        fm["fate"] = e.fate
    fm.update(e.extra)
    # Body is stored exactly as it follows the closing "---" line.
    return "---\n" + dump_yaml(fm) + "---\n" + e.body


def load_entity(file: Path, path: str) -> Entity:
    return parse_entity(read_text(file), path)


def validate_entity(e: Entity, path: str, limits: Limits) -> list[str]:
    msgs: list[str] = []
    for name in REQUIRED:
        if not getattr(e, name):
            msgs.append(f"{path}: missing required field '{name}'")
    if e.status and e.status not in ("active", "ended"):
        msgs.append(f"{path}: status must be 'active' or 'ended', got {e.status!r}")
    stem = path.rsplit("/", 1)[-1]
    if stem.endswith(".md"):
        stem = stem[:-3]
    if e.id and e.id != stem:
        msgs.append(f"{path}: id {e.id!r} does not match file name {stem!r}")
    if len(e.summary) > limits.summary_chars:
        msgs.append(f"{path}: summary is {len(e.summary)} characters, over {limits.summary_chars}")
    words = len(e.body.split())
    if words > limits.body_words:
        msgs.append(f"{path}: body is {words} words, over {limits.body_words}")

    def check_date(label: str, value) -> None:
        try:
            parse_date(value)
        except ValueError:
            msgs.append(f"{path}: {label} {value!r} is not a Y-MM-DD date")

    if e.as_of:
        check_date("as_of", e.as_of)
    if len(e.traits) > limits.traits_max:
        msgs.append(f"{path}: traits has {len(e.traits)} items, over {limits.traits_max}")
    for i, trait in enumerate(e.traits):
        if not isinstance(trait, dict):
            msgs.append(f"{path}: trait {i} is not a mapping")
            continue
        for k in ("what", "because", "since"):
            if not isinstance(trait.get(k), str) or not trait[k].strip():
                msgs.append(f"{path}: trait {i} is missing '{k}'")
        if isinstance(trait.get("what"), str) and len(trait["what"]) > limits.summary_chars:
            msgs.append(f"{path}: trait {i} what is {len(trait['what'])} characters, over {limits.summary_chars}")
        if isinstance(trait.get("since"), str) and trait["since"].strip():
            check_date(f"trait {i} since", trait["since"])
    for i, link in enumerate(e.links):
        if not isinstance(link, dict):
            msgs.append(f"{path}: link {i} is not a mapping")
            continue
        for k in ("to", "rel", "since"):
            if not link.get(k):
                msgs.append(f"{path}: link {i} is missing '{k}'")
        if link.get("since"):
            check_date(f"link {i} since", link["since"])
    for i, item in enumerate(e.ongoing):
        if isinstance(item, dict) and item.get("since"):
            check_date(f"ongoing {i} since", item["since"])
    if e.status == "ended":
        if e.ongoing:
            msgs.append(f"{path}: status is ended but ongoing is not empty")
        if not e.fate:
            msgs.append(f"{path}: status is ended but fate is missing")
    return msgs
