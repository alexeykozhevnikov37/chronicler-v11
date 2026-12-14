"""The application log: one rotating file per world with tracebacks and call outcomes (v10 §17.1)."""
import logging
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from chronicler.config import Limits

LOGGER = "chronicler"
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
_logger = logging.getLogger(LOGGER)
_previous_hooks: dict = {}


def log_path(logs_dir: Path, world: str | None = None) -> Path:
    """The log file of a world, or the application's own log when no world is open."""
    folder = Path(logs_dir) / world if world else Path(logs_dir)
    return folder / "chronicler.log"


def _uncaught(exc_type, exc, tb) -> None:
    _logger.error("uncaught exception", exc_info=(exc_type, exc, tb))
    _previous_hooks.get("sys", sys.__excepthook__)(exc_type, exc, tb)   # the console still shows it


def _uncaught_thread(args) -> None:
    _logger.error("uncaught exception in thread %s", getattr(args.thread, "name", "?"),
                  exc_info=(args.exc_type, args.exc_value, args.exc_traceback))
    _previous_hooks.get("thread", threading.__excepthook__)(args)


def close_logging() -> None:
    for handler in list(_logger.handlers):
        _logger.removeHandler(handler)
        handler.close()


def setup_logging(logs_dir: Path, limits: Limits, world: str | None = None) -> Path:
    """Write the log to `log_path(logs_dir, world)`, keep tracebacks of uncaught exceptions, and return the path.

    Calling it again switches the file. A folder that cannot be written costs the log, not the program."""
    path = log_path(logs_dir, world)
    close_logging()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(path, maxBytes=limits.log_bytes, backupCount=limits.log_backups,
                                      encoding="utf-8")
    except OSError as e:
        print(f"Chronicler: cannot write the log {path}: {e}", file=sys.stderr)
    else:
        handler.setFormatter(logging.Formatter(_FORMAT))
        _logger.addHandler(handler)
    _logger.setLevel(logging.INFO)
    _logger.propagate = False
    if sys.excepthook is not _uncaught:
        _previous_hooks["sys"] = sys.excepthook
        _previous_hooks["thread"] = threading.excepthook
    sys.excepthook = _uncaught
    threading.excepthook = _uncaught_thread
    return path


def call_sections(entry: dict) -> dict[str, list[str]]:
    """The file lists of a call entry as display strings. The log and the Debug view both draw from this.

    An entry written before these lists existed has no `dossier`, `foreign` or `failed_reads` keys; they read as empty."""
    minimal = set(entry.get("minimal") or [])
    reads = entry.get("reads") or []
    voluntary = []
    for r in reads:
        if isinstance(r, dict):
            path = r.get("path", "")
            if path not in minimal:
                voluntary.append(f"{path} ({r.get('class', '')})")
        else:
            voluntary.append(str(r))
    return {
        "dossier": [f"{d.get('path', '')} ({d.get('reason', '')})" for d in entry.get("dossier") or []],
        "foreign": [str(p) for p in entry.get("foreign") or []],
        "voluntary reads": voluntary,
        "failed reads": [f"{f.get('path', '')}: {f.get('reason', '')}" for f in entry.get("failed_reads") or []],
    }


def call_lines(entry: dict) -> list[tuple[int, str]]:
    """The lines a finished call puts in the log, as (level, text) pairs: the line of the call (what it was, seconds,
    tokens, why it failed), its tool counts and file lists on indented lines, one warning per failed read. The log and the Debug view
    both draw from this, so they show the same text. A moves entry is one line of the files the app moved."""
    if entry.get("kind") == "moves":
        moved = "; ".join(f"{k}: {', '.join(entry.get(k) or [])}" for k in ("archived", "revived", "restored"))
        return [(logging.INFO, f"moves {moved}")]
    usage = entry.get("usage") or {}
    what = entry.get("call") or entry.get("name") or entry.get("kind")
    line = (f"call {entry.get('kind')} {what} role={entry.get('role', '')} "
            f"seconds={float(entry.get('seconds') or 0):.1f} tokens={usage.get('input', 0)}/{usage.get('output', 0)}")
    if entry.get("failed"):
        detail = entry.get("failed_detail")
        lines = [(logging.WARNING, f"{line} failed={entry['failed']}{f': {detail}' if detail else ''}")]
    else:
        lines = [(logging.INFO, line)]
    if entry.get("tools"):
        lines.append((logging.INFO, "  tools: " + "; ".join(f"{n}={c}" for n, c in entry["tools"].items())))
    sections = call_sections(entry)
    for title in ("dossier", "foreign", "voluntary reads"):
        if sections[title]:
            lines.append((logging.INFO, f"  {title}: {'; '.join(sections[title])}"))
    for title in ("written", "merged"):
        if entry.get(title):
            lines.append((logging.INFO, f"  {title}: {'; '.join(str(p) for p in entry[title])}"))
    for f in entry.get("failed_reads") or []:
        lines.append((logging.WARNING, f"read failed role={entry.get('role', '')} path={f.get('path', '')} "
                                       f"reason={f.get('reason', '')}"))
    return lines


def log_call(entry: dict) -> None:
    """Write the lines of `call_lines` to the log."""
    for level, text in call_lines(entry):
        _logger.log(level, "%s", text)


_PATH_TOOLS = {"write_files": ("files", "path"), "replace_in_files": ("edits", "path"), "touch_files": ("paths", None)}


def tool_label(name: str, args) -> str:
    """The name of a tool use for the request line; a tool that writes files gets the paths it was asked to
    touch, as `write_files[a.md;b.md]`, in the order given and without repeats."""
    spec = _PATH_TOOLS.get(name)
    items = args.get(spec[0]) if spec and isinstance(args, dict) else None
    if not isinstance(items, list):
        return name
    paths = [i.get(spec[1]) if spec[1] else i for i in items if isinstance(i, (dict, str))]
    paths = list(dict.fromkeys(p for p in paths if isinstance(p, str)))
    return f"{name}[{';'.join(paths)}]" if paths else name


def log_request(label: str, turn: int, usage, tools: list[str] | None = None) -> None:
    """The line of one request of a call: its fresh, cache-read and cache-written input tokens, and the output,
    then, when the model asked for tools in this turn, their labels (`tool_label`) in the order asked."""
    def get(name):
        return getattr(usage, name, None) or 0
    fresh, read, write = get("input_tokens"), get("cache_read_input_tokens"), get("cache_creation_input_tokens")
    used = f" tools={','.join(tools)}" if tools else ""
    _logger.info("request %s turn=%d input=%d cache_read=%d cache_write=%d total_input=%d output=%d%s",
                 label, turn, fresh, read, write, fresh + read + write, get("output_tokens"), used)


def log_invalid(label: str, noun: str, errors: list[str], attempt: int, attempts: int) -> None:
    """One warning for an answer that failed validation, with every error (the model's text is not logged)."""
    _logger.warning("call %s: invalid %s (attempt %d of %d): %s", label, noun, attempt, attempts, "; ".join(errors))


def log_tool_error(label: str, tool: str, reason: str, path: str | None = None) -> None:
    """One warning for a tool call that was refused, or for one file of a batch that failed: the call, the tool,
    the file when there is one, and the reason."""
    where = f" path={path}" if path is not None else ""
    _logger.warning("tool error %s tool=%s%s reason=%s", label, tool, where, " ".join(str(reason).split()))
