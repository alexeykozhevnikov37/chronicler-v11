"""UTF-8 text IO and YAML helpers shared by every module."""
from pathlib import Path

import yaml


class _Loader(yaml.SafeLoader):
    pass


# Keep dates such as 1000-01-01 as plain strings.
_Loader.yaml_implicit_resolvers = {
    k: [(tag, rx) for tag, rx in v if tag != "tag:yaml.org,2002:timestamp"]
    for k, v in yaml.SafeLoader.yaml_implicit_resolvers.items()
}


def read_text(path: Path) -> str:
    text = Path(path).read_bytes().decode("utf-8")
    if text.startswith("﻿"):
        text = text[1:]
    return text.replace("\r\n", "\n")


def write_text(path: Path, text: str) -> None:
    path = Path(path)
    data = text.encode("utf-8")  # encode first: a bad string must not touch the file system
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def load_yaml(text: str):
    return yaml.load(text, Loader=_Loader)


def dump_yaml(obj) -> str:
    return yaml.safe_dump(obj, sort_keys=False, allow_unicode=True)
