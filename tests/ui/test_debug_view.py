from src.ui.debug_view import debug_lines

STEP = {"kind": "step", "started": "2026-12-14T10:00:00+00:00", "seconds": 12.34, "model_seconds": 10.06,
        "usage": {"input": 100, "output": 20}, "tools": {"read_files": 2, "history_add": 1},
        "written": ["current.md"], "history_read": ["h-000001", "h-000002"], "history_added": 3,
        "errors": ["current.md: wrong date"]}


def test_debug_lines_per_call():
    lines = debug_lines([STEP, {"kind": "intake", "started": "2026-12-14T10:01:00+00:00", "seconds": 1.0,
                                "model_seconds": 0.9, "usage": {"input": 5, "output": 6}, "failed": "api",
                                "failed_detail": "overloaded"}])
    assert lines == [
        "step started=2026-12-14T10:00:00+00:00 model_seconds=10.1",
        "INFO call step seconds=12.3 tokens=100/20",
        "INFO   tools: read_files=2; history_add=1",
        "INFO   written: current.md",
        "INFO   history read: h-000001; h-000002",
        "INFO   history added: 3",
        "INFO   error: current.md: wrong date",
        "intake started=2026-12-14T10:01:00+00:00 model_seconds=0.9",
        "WARNING call intake seconds=1.0 tokens=5/6 failed=api: overloaded"]


def test_debug_lines_tolerate_missing_keys():
    assert debug_lines([{"kind": "span"}]) == ["span started= model_seconds=0.0",
                                              "INFO call span seconds=0.0 tokens=0/0"]


def test_debug_dialog_opens(qtbot, world_view, fake_session):
    fake_session.messages.items[-1].debug = [{"kind": "explore", "seconds": 1.0}]
    world_view.refresh()
    world_view.panel.list.setCurrentRow(world_view.panel.list.count() - 1)
    world_view.debug_button.click()
    d = world_view.debug_dialog
    assert d.windowTitle().startswith("Debug: ") and d.width() >= 1000 and d.height() >= 600
    assert "call explore" in d.view.toPlainText()
