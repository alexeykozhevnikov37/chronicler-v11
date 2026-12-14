"""The shared fixtures run on FakeRepo by default and on real git for `git`-marked tests."""
import pytest

from chronicler.gitops import Repo
from chronicler.session import WorldSession
from tests.fake_repo import FakeRepo
from tests.fakes import FakeClient
from tests.repo_builders import build_genesis_repo
from tests.test_genesis import client_for, flow_of, full_script  # noqa: F401  (client_for is a fixture)


@pytest.fixture
def default_mode(request):
    if request.config.getoption("--real-git"):
        pytest.skip("checks the default (fake) mode")


def test_default_backend_is_fake(repo, default_mode):
    assert isinstance(repo, FakeRepo)


@pytest.mark.git
def test_marked_test_gets_real_git(repo):
    assert type(repo) is Repo


def test_session_builds_fake_repo(settings, world, tmp_path, repo_cls, default_mode):
    main = settings.worlds_home / "testia"
    built = build_genesis_repo(repo_cls, world, tmp_path, main=main, agent=settings.worlds_home / ".agents" / "testia")
    s = WorldSession.open(settings, "testia", FakeClient([]), lambda e: None)
    try:
        assert isinstance(s.app.repo, FakeRepo)
        assert s.app.repo.subjects() == built.subjects()
    finally:
        s.close()


def test_genesis_builds_fake_repo(settings, client_for, repo_cls, default_mode):  # noqa: F811
    wid = flow_of(settings, client_for, full_script()).confirm()
    made = repo_cls(settings.worlds_home / wid, settings.worlds_home / ".agents" / wid)
    assert isinstance(made, FakeRepo) and made.last_subject() == "[valdoria] P1 100-01-01 | genesis"
