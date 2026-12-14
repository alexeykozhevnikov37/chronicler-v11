import sys
import threading

import pytest

from chronicler import gitops
from chronicler.config import Limits
from chronicler.logs import close_logging, log_call, log_path, setup_logging


@pytest.fixture
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "chronicler.log"
    monkeypatch.setattr(sys, "excepthook", lambda *a: None)       # what the app chains to
    monkeypatch.setattr(threading, "excepthook", lambda args: None)
    yield path
    close_logging()


def _text(path) -> str:
    for h in __import__("logging").getLogger("chronicler").handlers:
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
    log_call({"kind": "chronicler", "call": "intake", "seconds": 1.5, "usage": {"input": 10, "output": 5},
              "failed": "invalid_report", "text": "SECRET MODEL TEXT"})
    text = _text(log_file)
    assert "intake" in text and "10/5" in text and "invalid_report" in text and "SECRET" not in text


def test_failure_detail_is_logged(log_file):
    setup_logging(log_file.parent, Limits())
    log_call({"kind": "agent", "name": "T1-4-economy", "role": "economy", "failed": "invalid_report",
              "failed_detail": "report: 1200 words, at most 1000 are allowed"})
    assert "failed=invalid_report: report: 1200 words" in _text(log_file)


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
    entry = {"kind": "chronicler", "call": "FIRSTCALL", "seconds": 1, "usage": {}}
    setup_logging(log_file.parent, Limits())
    log_call(entry)
    world_log = setup_logging(log_file.parent, Limits(), "ruruk")
    log_call({**entry, "call": "SECONDCALL"})
    assert world_log == log_file.parent / "ruruk" / "chronicler.log"
    assert "FIRSTCALL" in _text(log_file) and "SECONDCALL" not in _text(log_file)
    assert "SECONDCALL" in _text(world_log) and "FIRSTCALL" not in _text(world_log)


def test_unwritable_logs_dir_does_not_raise(log_file, tmp_path, capsys):
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    path = setup_logging(blocker / "logs", Limits())
    log_call({"kind": "chronicler", "call": "x", "seconds": 1, "usage": {}})
    assert path == blocker / "logs" / "chronicler.log" and "log" in capsys.readouterr().err


def test_gitignore_lists_logs():
    root = __import__("pathlib").Path(__file__).resolve().parent.parent
    assert "logs/" in (root / ".gitignore").read_text(encoding="utf-8").split()


def test_call_sections_old_entry():
    from chronicler.logs import call_sections
    out = call_sections({"kind": "agent", "reads": [{"path": "a.md", "class": "foreign"}], "minimal": []})
    assert list(out) == ["dossier", "foreign", "voluntary reads", "failed reads"]
    assert out["dossier"] == [] and out["foreign"] == [] and out["failed reads"] == []
    assert out["voluntary reads"] == ["a.md (foreign)"]
    assert all(v == [] for v in call_sections({}).values())


def test_call_sections_voluntary_reads_skip_minimal():
    from chronicler.logs import call_sections
    e = {"minimal": ["x.md"], "reads": [{"path": "x.md", "class": "own"}, {"path": "y.md", "class": "own"}]}
    assert call_sections(e)["voluntary reads"] == ["y.md (own)"]


def test_log_call_writes_file_lists_on_indented_lines(log_file):
    setup_logging(log_file.parent, Limits())
    log_call({"kind": "agent", "name": "T1-1-factions", "role": "factions", "seconds": 1.0,
              "usage": {"input": 1, "output": 2}, "minimal": [],
              "dossier": [{"path": "factions/a.md", "reason": "ongoing"}],
              "foreign": ["population/b.md"],
              "reads": [{"path": "factions/c.md", "class": "own"}],
              "failed_reads": [{"path": "factions/nope.md", "reason": "file 'factions/nope.md' does not exist"}]})
    text = _text(log_file)
    lines = text.splitlines()
    i = next(n for n, l in enumerate(lines) if "call agent T1-1-factions" in l)
    assert "  dossier: factions/a.md (ongoing)" in lines[i + 1]
    assert "  foreign: population/b.md" in lines[i + 2]
    assert "  voluntary reads: factions/c.md (own)" in lines[i + 3]
    warn = next(l for l in lines if "read failed" in l)
    assert "WARNING" in warn and "factions/nope.md" in warn and "role=factions" in warn


def test_call_lines_list_written_and_merged_files():
    from chronicler.logs import call_lines
    texts = [t for _, t in call_lines({"kind": "agent", "name": "T1-1-factions", "role": "factions",
                                       "written": ["factions/a.md", "factions/b.md"], "merged": ["factions/c.md"]})]
    assert "  written: factions/a.md; factions/b.md" in texts
    assert "  merged: factions/c.md" in texts
    assert not any("written" in t or "merged" in t for _, t in call_lines({"kind": "agent", "role": "x"}))


def test_call_lines_show_tool_counts():
    import logging
    from chronicler.logs import call_lines
    lines = call_lines({"kind": "agent", "name": "T1", "role": "x", "tools": {"read_files": 3, "write_files": 1}})
    assert (logging.INFO, "  tools: read_files=3; write_files=1") in lines


def test_call_lines_without_tools_show_no_tools_line():
    from chronicler.logs import call_lines
    for entry in ({"kind": "agent", "role": "x"}, {"kind": "agent", "role": "x", "tools": {}}):
        assert not any("tools" in t for _, t in call_lines(entry))


def test_log_request_ends_with_the_tools_of_the_turn():
    import logging
    from types import SimpleNamespace
    from chronicler.logs import _logger, log_request
    u = SimpleNamespace(input_tokens=1, output_tokens=2, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    records = []
    h = logging.Handler(); h.emit = records.append
    _logger.addHandler(h); _logger.setLevel(logging.INFO)
    try:
        log_request("L", 1, u, ["read_files", "write_files"])
        log_request("L", 2, u, [])
        log_request("L", 3, u)
    finally:
        _logger.removeHandler(h)
    msgs = [r.getMessage() for r in records]
    assert msgs[0].endswith("output=2 tools=read_files,write_files")
    assert all("tools=" not in m for m in msgs[1:])


def test_tool_label_names_the_paths_of_file_tools():
    from chronicler.logs import tool_label
    assert tool_label("write_files", {"files": [{"path": "a.md", "content": "x"}, {"path": "b.md"}]}) == "write_files[a.md;b.md]"
    assert tool_label("touch_files", {"paths": ["a.md", "a.md", "c.md"]}) == "touch_files[a.md;c.md]"
    assert tool_label("replace_in_files", {"edits": [{"path": "a.md", "old_text": "o", "new_text": "n"}]}) == "replace_in_files[a.md]"
    assert tool_label("read_files", {"paths": ["a.md"]}) == "read_files"
    assert tool_label("write_files", {"files": "bad"}) == "write_files"
    assert tool_label("write_files", None) == "write_files"
