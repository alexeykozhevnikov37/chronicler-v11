import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import shutil  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _own_prefs(tmp_path, monkeypatch):
    """The units preference of a UI test never reaches the user's real file."""
    monkeypatch.setenv("CHRONICLER_PREFS", str(tmp_path / "prefs.json"))


@pytest.fixture
def many_worlds(settings, world, repo_cls):
    for i in range(7):
        wid = f"world-{i}"
        r = repo_cls.init(settings.worlds_home / wid, settings.worlds_home / ".agents" / wid)
        shutil.copytree(world, r.main, dirs_exist_ok=True)
        r.commit_main("genesis")
        r.tag_prompt(1)
    return settings


@pytest.fixture
def fake_flow():
    from tests.ui.fake_flow import FakeFlow
    return FakeFlow()


@pytest.fixture
def opened():
    return []


@pytest.fixture
def window(qtbot, settings, fake_flow, opened):
    from chronicler.ui.app import MainWindow
    from tests.ui.fake_session import FakeSession

    def session_factory(settings, wid, client, progress):
        opened.append(wid)
        return FakeSession(wid)

    w = MainWindow(settings, lambda: "client", session_factory=session_factory,
                   genesis_factory=lambda *a: fake_flow)
    qtbot.addWidget(w)
    w.show()
    return w


@pytest.fixture
def fake_session(window):
    from tests.ui.fake_session import FakeSession
    s = FakeSession()
    s.progress = window.runner.emit_progress
    return s


@pytest.fixture
def world_view(window, fake_session):
    window.open_world(fake_session)
    return window.world_view


@pytest.fixture
def actions(world_view):
    return world_view.actions
