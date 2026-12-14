from chronicler.ui.debug_view import debug_lines


def test_debug_lines_match_the_world_log():
    lines = debug_lines([
        {"kind": "agent", "name": "T1-1-economy", "role": "economy", "mode": "tick", "started": "2026-12-07T10:00:00",
         "seconds": 12.34, "model_seconds": 10.0, "usage": {"input": 100, "output": 20},
         "minimal": ["world.yaml"], "reads": [{"path": "factions/velm.md", "class": "foreign"}],
         "failed": "refusal", "failed_reads": [{"path": "x.md", "reason": "gone"}]},
        {"kind": "chronicler", "call": "intake", "seconds": 1.0, "usage": {"input": 5, "output": 6}},
        {"kind": "moves", "archived": ["old"], "revived": [], "restored": ["velm"]}])
    assert lines[0] == ("2026-12-07T10:00:00 WARNING call agent T1-1-economy role=economy seconds=12.3 "
                        "tokens=100/20 failed=refusal")
    assert "2026-12-07T10:00:00 INFO   voluntary reads: factions/velm.md (foreign)" in lines
    assert any("read failed role=economy path=x.md reason=gone" in line for line in lines)
    assert "INFO call chronicler intake role= seconds=1.0 tokens=5/6" in lines
    assert lines[-1] == "INFO moves archived: old; revived: ; restored: velm"


def test_debug_lines_tolerate_missing_keys():
    assert debug_lines([{"kind": "agent", "reads": [{}, {"path": "a.md"}], "minimal": []}])


def test_debug_dialog_opens(qtbot, world_view, fake_session):
    fake_session.messages.items[-1].debug = [{"kind": "chronicler", "call": "explore_answer", "seconds": 1.0}]
    world_view.refresh()
    world_view.panel.list.setCurrentRow(world_view.panel.list.count() - 1)
    world_view.debug_button.click()
    d = world_view.debug_dialog
    assert d.windowTitle().startswith("Debug: ") and d.width() >= 1000 and d.height() >= 600
    assert "call chronicler explore_answer" in d.view.toPlainText()
