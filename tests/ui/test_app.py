import threading
from dataclasses import replace

import pytest
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QApplication, QMessageBox

from src.gitops import GitError
from src.session import SessionError
from src.ui.app import MainWindow
from src.ui.runner import Runner
from tests.ui.fake_session import FakeSession


def test_runner_ask_and_stop(qtbot):
    r = Runner()
    got = []
    r.asked.connect(lambda obj: r.answer(obj * 2))
    r.finished.connect(got.append)
    r.start(lambda: r.ask(21))
    qtbot.waitUntil(lambda: got == [42])
    flag = threading.Event()
    r.asked.disconnect()
    r.start(lambda: r.ask(1))
    qtbot.waitUntil(lambda: r.busy)
    r.stop(flag.set)
    qtbot.waitUntil(lambda: not r.busy)
    assert flag.is_set() and got == [42]


def test_runner_failed(qtbot):
    r = Runner()
    errors = []
    r.failed.connect(errors.append)
    r.start(lambda: 1 / 0)
    qtbot.waitUntil(lambda: errors == ["division by zero"])
    assert not r.busy


def test_start_menu_without_key(qtbot, monkeypatch, settings):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    w = MainWindow(settings, lambda: None); qtbot.addWidget(w)
    assert not w.start.new_button.isEnabled() and "ANTHROPIC_API_KEY" in w.start.notice.text()
    assert not w.start.load_button.isEnabled()


def test_load_world_scrolls_and_font(qtbot, settings, monkeypatch, many_worlds):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    w = MainWindow(settings, lambda: None); qtbot.addWidget(w)
    w.start.load_button.click()
    lst = w.load.list
    assert lst.count() == 7 and lst.maximumHeight() <= lst.sizeHintForRow(0) * 5 + 2 * lst.frameWidth() + 1
    assert QApplication.instance().font().family() == "Verdana" or "Verdana" in QApplication.instance().styleSheet()


@pytest.mark.parametrize("error, shown", [
    (SessionError("Commits the Chronicler did not make: abc1234"), "Commits the Chronicler did not make: abc1234"),
    (GitError("git fetch: no route"), "The world could not be opened: git fetch: no route")])
def test_load_world_row_shows_blocked_reason_and_stays(qtbot, settings, monkeypatch, many_worlds, error, shown):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    opened = []

    def factory(s, wid, client, progress):
        opened.append(wid)
        if len(opened) == 1:
            raise error
        return FakeSession()

    w = MainWindow(settings, lambda: "client", session_factory=factory); qtbot.addWidget(w)
    w.start.load_button.click()
    first = w.load.list.item(0).text()
    w.load.list.itemActivated.emit(w.load.list.item(0))
    assert w.load.list.item(0).text() == f"{first}\n{shown}" and w.load.list.count() == 7
    assert w.stack.currentWidget() is w.load
    assert shown not in w.load.list.item(1).text()
    w.load.list.itemActivated.emit(w.load.list.item(0))
    assert len(opened) == 2 and w.stack.currentWidget() is w.world_view


def test_load_world_lists_a_locked_world_with_its_reason(qtbot, settings, monkeypatch, many_worlds, repo_cls):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    w = MainWindow(settings, lambda: None); qtbot.addWidget(w)
    with repo_cls(settings.worlds_home / "world-3").lock():
        w.start.load_button.click()
        row = w.load.ids.index("world-3")
        assert "locked by another Chronicler process" in w.load.list.item(row).text()
        w.load.list.itemActivated.emit(w.load.list.item(row))   # the real session refuses it
        assert "lock file" in w.load.list.item(row).text()
        assert w.stack.currentWidget() is w.load and w.load.list.count() == 7


def test_close_while_busy_asks(qtbot, settings, monkeypatch):
    w = MainWindow(settings, lambda: None); qtbot.addWidget(w)
    w.runner.busy = True
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.No)
    ev = QCloseEvent(); w.closeEvent(ev)
    assert not ev.isAccepted()
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    ev = QCloseEvent(); w.closeEvent(ev)
    assert ev.isAccepted()
    w.runner.busy = False


def test_close_waits_for_worker_before_releasing(qtbot, settings, monkeypatch):
    import threading
    order, flag, released = [], threading.Event(), threading.Event()
    w = MainWindow(settings, lambda: None); qtbot.addWidget(w)

    class S:
        def stop(self): order.append("stop"); flag.set()
        def close(self): order.append("close")
    w.session = S()
    def work():
        flag.wait(5)
        released.wait(0.3)
        order.append("worker done")
    w.runner.start(work)
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.Yes)
    ev = QCloseEvent(); w.closeEvent(ev)
    assert ev.isAccepted() and order == ["stop", "worker done", "close"]


def test_runner_failure_is_logged(qtbot, tmp_path):
    from src.logs import close_logging, setup_logging
    from src.config import Limits
    setup_logging(tmp_path / "logs", Limits())
    try:
        r = Runner()
        errors = []
        r.failed.connect(errors.append)
        r.start(lambda: (_ for _ in ()).throw(ValueError("boom")))
        qtbot.waitUntil(lambda: errors == ["boom"])
        close_logging()
        text = (tmp_path / "logs" / "chronicler.log").read_text(encoding="utf-8")
        assert "boom" in text and "Traceback" in text
    finally:
        close_logging()


def test_user_steps_are_logged(qtbot, settings, tmp_path, monkeypatch):
    from src.logs import close_logging
    import src.ui.app as app_module
    monkeypatch.setattr(app_module, "save_units", lambda *a: None)
    w = MainWindow(replace(settings, logs_dir=tmp_path / "L"), lambda: None); qtbot.addWidget(w)
    try:
        w.show_start()
        w.set_units("imperial")
        w.show_genesis()
        for h in __import__("logging").getLogger("chronicler").handlers:
            h.flush()
        text = (tmp_path / "L" / "chronicler.log").read_text(encoding="utf-8")
    finally:
        close_logging()
    for line in ("Start menu", "Update settings: units=imperial", "Start Genesis"):
        assert line in text


def test_loading_a_world_writes_its_log_under_its_id(qtbot, window, many_worlds, tmp_path):
    from src.logs import close_logging
    window.settings = replace(window.settings, logs_dir=tmp_path / "L")
    try:
        window.show_load()
        window.load._open(window.load.list.item(0))
        assert (tmp_path / "L" / window.load.ids[0] / "chronicler.log").is_file()
        window.show_start()
        assert (tmp_path / "L" / "chronicler.log").is_file()
    finally:
        close_logging()


def test_missing_prompt_file_stops_the_start(tmp_path, monkeypatch, settings):
    import src.ui.app as app_module
    from src.logs import close_logging
    empty = replace(settings, prompts_dir=tmp_path / "no-prompts", logs_dir=tmp_path / "L")
    monkeypatch.setattr(app_module, "load_settings", lambda: empty)
    try:
        with pytest.raises(FileNotFoundError, match="Chronicler-step-prompt.md"):
            app_module.main()
    finally:
        close_logging()
