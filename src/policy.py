"""Read/write policy for agent file access (spec 8.4)."""
import re

from chronicler.roles import CANON_FILE, CANON_STEMS, DOMAIN_ROLES, FOLDER, TECH_FILE, TECH_READ

_FOLDERS = frozenset(FOLDER.values())
_BAD_CHARS = frozenset('<>:"|?*')
_RESERVED = frozenset({"CON", "PRN", "AUX", "NUL"}
                      | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)})
_DRIVE = re.compile(r"^[A-Za-z]:")


class PathError(ValueError):
    pass


def normalize_path(path: str) -> str:
    if not isinstance(path, str) or not path:
        raise PathError("path is empty")
    if "\0" in path:
        raise PathError("path contains a NUL character")
    p = path.replace("\\", "/")
    if _DRIVE.match(p):
        raise PathError(f"path {path!r} has a drive letter")
    if p.startswith("/"):
        raise PathError(f"path {path!r} is absolute")
    while p.startswith("./"):
        p = p[2:]
    if not p:
        raise PathError("path is empty")
    if p.endswith("/"):
        raise PathError(f"path {path!r} ends with '/'")
    for seg in p.split("/"):
        if seg == "":
            raise PathError(f"path {path!r} has an empty segment")
        if seg == "..":
            raise PathError(f"path {path!r} contains '..'")
        if seg == ".":
            raise PathError(f"path {path!r} contains '.' segment")
        if any(c in _BAD_CHARS or ord(c) < 0x20 for c in seg):
            raise PathError(f"path {path!r} contains a character not allowed in file names")
        if seg[-1] in ". ":
            raise PathError(f"path {path!r} has a segment ending in a dot or space")
        if seg.split(".", 1)[0].upper() in _RESERVED:
            raise PathError(f"path {path!r} uses a reserved device name")
    return p


def _entity(path: str) -> tuple[str, str] | None:
    """(folder, name) for `<folder>/<name>.md` with a domain folder."""
    parts = path.split("/")
    if len(parts) == 2 and parts[0] in _FOLDERS and parts[1].endswith(".md") and len(parts[1]) > 3:
        return parts[0], parts[1][:-3]
    return None


def _archive(path: str) -> bool:
    parts = path.split("/")
    return len(parts) == 3 and parts[0] == "_archive" and _entity("/".join(parts[1:])) is not None


def _canon(path: str) -> str | None:
    parts = path.split("/")
    if len(parts) == 2 and parts[0] == "canon" and parts[1].endswith(".md") and parts[1][:-3] in CANON_STEMS:
        return parts[1][:-3]
    return None


def _observations(path: str) -> str | None:
    parts = path.split("/")
    if len(parts) == 2 and parts[0] == "observations" and parts[1].endswith(".md") and parts[1][:-3] in _FOLDERS:
        return parts[1][:-3]
    return None


def _reports(path: str) -> str | None:
    parts = path.split("/")
    if len(parts) == 2 and parts[0] == "reports" and parts[1].endswith(".md") and parts[1][:-3] in DOMAIN_ROLES:
        return parts[1][:-3]
    return None


def _chronicle(path: str) -> bool:
    parts = path.split("/")
    return len(parts) == 2 and parts[0] == "chronicle" and parts[1].endswith(".md") and len(parts[1]) > 3


def _tech(path: str) -> str | None:
    parts = path.split("/")
    if len(parts) == 2 and parts[0] == "technology" and parts[1].endswith(".yaml") and len(parts[1]) > 5:
        return parts[1][:-5]
    return None


def classify(role: str, path: str) -> str | None:
    if path == "world.yaml":
        return "world"
    ent = _entity(path)
    if ent:
        return "own" if FOLDER.get(role) == ent[0] else "foreign"
    if _archive(path):
        return "archive"
    if _canon(path) is not None:
        return "canon"
    if _chronicle(path):
        return "chronicle"
    if _observations(path) is not None:
        return "observations"
    if _reports(path) is not None:
        return "reports"
    if _tech(path) is not None:
        return "technology"
    return None


def can_read(role: str, path: str, mode: str = "tick") -> bool:
    """`mode` is the mode the call was built in; in an `explore` call a domain role also reads the
    chronicle and the archive of its own folder."""
    cls = classify(role, path)
    if cls is None:
        return False
    if cls == "chronicle":
        return mode == "explore" and role in DOMAIN_ROLES
    if cls == "archive" and mode == "explore" and role in DOMAIN_ROLES:
        return path.split("/")[1] == FOLDER[role]
    if cls in ("own", "foreign", "world"):
        return True
    if cls in ("observations", "reports"):
        return role in DOMAIN_ROLES
    if role == "continuity":
        return True
    if cls == "archive":
        return False
    if cls == "canon":
        return _canon(path) in ("general", CANON_FILE.get(role))
    return _tech(path) in TECH_READ.get(role, ())


def can_write(role: str, path: str) -> bool:
    if role == "continuity":
        return _canon(path) is not None or path == "technology/general.yaml"
    if role not in DOMAIN_ROLES:
        return False
    ent = _entity(path)
    if ent:
        return ent[0] == FOLDER[role]
    if _observations(path) is not None:
        return _observations(path) == FOLDER[role]
    stem = _tech(path)
    return stem is not None and stem == TECH_FILE[role]
