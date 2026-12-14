import logging
import sys
import threading
from types import SimpleNamespace

import pytest

from src import gitops
from src.config import Limits
from src.logs import (_logger, call_lines, close_logging, log_call, log_path, log_request, setup_logging,
                      tool_label)


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "chronicler.log"
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)       # what the app chains to
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    yield path
    close_logging()


def _text(path) -> str:
    for h in _logger.handlers:
        h.flush()
    return path.read_text(encoding="utf-8")


def test_setup_logging_creates_the_file(log_file):
    assert setup_logging(log_file.parent, Limits()) == log_file
    assert log_file.exists() and "log file" not in _text(log_file)


def test_uncaught_exception_is_logged_with_traceback(log_file):
    setup_logging(log_file.parent, Limits())
    try:
        raise ValueError("kaboom")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    text = _text(log_file)
    assert "kaboom" in text and "Traceback" in text


def test_uncaught_thread_exception_is_logged(log_file):
    setup_logging(log_file.parent, Limits())

    def boom():
        raise RuntimeError("in a thread")
    t = threading.Thread(target=boom)
    t.start()
    t.join()
    assert "in a thread" in _text(log_file)


def test_git_failure_is_logged(log_file, tmp_path):
    setup_logging(log_file.parent, Limits())
    with pytest.raises(gitops.GitError):
        gitops._git(tmp_path, "no-such-command")
    text = _text(log_file)
    assert "no-such-command" in text and "failed" in text


def test_call_outcome_is_logged_without_model_text(log_file):
    setup_logging(log_file.parent, Limits())
    log_call({"kind": "intake", "seconds": 1.5, "usage": {"input": 10, "output": 5},
              "failed": "invalid_answer", "text": "SECRET MODEL TEXT"})
    text = _text(log_file)
    assert "call intake" in text and "10/5" in text and "invalid_answer" in text and "SECRET" not in text


def test_the_previous_excepthook_still_runs(log_file):
    seen = []
    sys.excepthook = lambda *a: seen.append(a[1])
    setup_logging(log_file.parent, Limits())
    try:
        raise ValueError("startup")
    except ValueError:
        sys.excepthook(*sys.exc_info())
    assert len(seen) == 1 and "startup" in _text(log_file)


def test_log_path_per_world(tmp_path):
    assert log_path(tmp_path) == tmp_path / "chronicler.log"
    assert log_path(tmp_path, "ruruk") == tmp_path / "ruruk" / "chronicler.log"


def test_switching_world_moves_the_records(log_file):
    entry = {"kind": "FIRSTCALL", "seconds": 1, "usage": {}}
    setup_logging(log_file.parent, Limits())
    log_call(entry)
    world_log = setup_logging(log_file.parent, Limits(), "ruruk")
    log_call({**entry, "kind": "SECONDCALL"})
    assert world_log == log_file.parent / "ruruk" / "chronicler.log"
    assert "FIRSTCALL" in _text(log_file) and "SECONDCALL" not in _text(log_file)
    assert "SECONDCALL" in _text(world_log) and "FIRSTCALL" not in _text(world_log)


def test_unwritable_logs_dir_does_not_raise(log_file, tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    path = setup_logging(blocker / "logs", Limits())
    log_call({"kind": "span", "seconds": 1, "usage": {}})
    assert path == blocker / "logs" / "chronicler.log" and "log" in capsys.readouterr().err


def test_gitignore_lists_logs():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    assert "logs/" in (root / ".gitignore").read_text(encoding="utf-8").split()


def test_call_lines_of_a_call_with_tools():
    e = {"kind": "step", "seconds": 12.34, "usage": {"input": 900, "output": 80},
         "tools": {"history_read": 2, "write_files": 1}, "written": ["current.md"],
         "history_read": ["h-000001", "h-000004"], "history_added": 3, "errors": ["current.md: wrong date"]}
    assert [t for _, t in call_lines(e)] == [
        "call step seconds=12.3 tokens=900/80", "  tools: history_read=2; write_files=1", "  written: current.md",
        "  history read: h-000001; h-000004", "  history added: 3", "  error: current.md: wrong date"]
    assert all(level == logging.INFO for level, _ in call_lines(e))


def test_empty_parts_of_a_call_have_no_lines():
    empty = {"tools": {}, "written": [], "history_read": [], "history_added": 0, "errors": []}
    for entry in ({"kind": "span"}, {"kind": "step", **empty}):
        assert [t for _, t in call_lines(entry)] == [f"call {entry['kind']} seconds=0.0 tokens=0/0"]


def test_one_line_per_error():
    texts = [t for _, t in call_lines({"kind": "step", "errors": ["a: one", "b: two"]})]
    assert texts[1:] == ["  error: a: one", "  error: b: two"]


def test_failed_call_line_is_a_warning():
    e = {"kind": "step", "failed": "lint", "failed_detail": "current.md: wrong date", "tools": {"write_files": 1}}
    lines = call_lines(e)
    assert lines[0] == (logging.WARNING,
                        "call step seconds=0.0 tokens=0/0 failed=lint: current.md: wrong date")
    assert lines[1] == (logging.INFO, "  tools: write_files=1")
    assert call_lines({"kind": "span", "failed": "stopped"})[0][1].endswith("failed=stopped")


def test_log_call_writes_the_lines(log_file):
    setup_logging(log_file.parent, Limits())
    log_call({"kind": "step", "written": ["current.md"]})
    lines = _text(log_file).splitlines()
    assert "call step" in lines[0] and "  written: current.md" in lines[1]


def test_log_request_ends_with_the_tools_of_the_turn():
    u = SimpleNamespace(input_tokens=1, output_tokens=2, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    records = []
    h = logging.Handler()
    h.emit = records.append
    _logger.addHandler(h)
    _logger.setLevel(logging.INFO)
    try:
        log_request("L", 1, u, ["read_files", "write_files"])
        log_request("L", 2, u, [])
        log_request("L", 3, u)
    finally:
        _logger.removeHandler(h)
    msgs = [r.getMessage() for r in records]
    assert msgs[0].endswith("output=2 tools=read_files,write_files")
    assert all("tools=" not in m for m in msgs[1:])


def test_tool_label_lists_paths_of_writing_tools():
    assert tool_label("delete_files", {"paths": ["knowledge/a.md"]}) == "delete_files[knowledge/a.md]"
    files = [{"path": "a.md", "content": "x"}, {"path": "b.md"}, {"path": "a.md"}]
    assert tool_label("write_files", {"files": files}) == "write_files[a.md;b.md]"
    assert tool_label("replace_in_files", {"edits": [{"path": "a.md", "old_text": "o"}]}) == "replace_in_files[a.md]"
    assert tool_label("read_files", {"paths": ["a.md"]}) == "read_files"
    assert tool_label("write_files", {"files": "bad"}) == "write_files"
    assert tool_label("write_files", None) == "write_files"
