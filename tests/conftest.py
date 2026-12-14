import json

import pytest

from src.config import AppConfig, Settings
from src.engine import App
from src.gitops import Repo
from src.prompts import CALL_KINDS, prompt_name
from src.textio import dump_yaml, write_text
from tests.fake_repo import FakeRepo
from tests.repo_builders import Tamper, build_genesis_repo

collect_ignore = [
    "ui",
]


@pytest.fixture
def world(tmp_path):
    w = tmp_path / "worlds" / "testia"
    months = [{"name": f"M{i:02d}", "days": 30} for i in range(1, 13)]
    seasons = [
        {"name": n, "months": [f"M{i:02d}" for i in range(s, s + 3)]}
        for n, s in (("Spring", 1), ("Summer", 4), ("Autumn", 7), ("Winter", 10))
    ]
    write_text(w / "world.yaml", dump_yaml({
        "name": "Testia", "known_world": False, "magic": "low", "magic_notes": "",
        "start_date": "100-01-01",
        "calendar": {"months": months, "seasons": seasons},
    }))
    write_text(w / "world_notes.md", "- [n-01] Name new towns after rivers. (source: P-0001)\n")
    write_text(w / "state.yaml", dump_yaml({"date": "100-01-01", "last_span": None}))
    write_text(w / "knowledge" / "boundaries.md",
        "# Boundaries\n"
        "What this world deliberately leaves undefined.\n"
        "\n"
        "- [b-01] What lies beyond the Western Sea\n")
    write_text(w / "knowledge" / "lands.md",
        "# Lands\n"
        "The regions of Testia and their nature.\n"
        "\n"
        "Karth is a walled city on the river Ael.\n")
    write_text(w / "current.md",
        "Current as of 100-01-01.\n"
        "\n"
        "## Ongoing\n"
        "- Karth: besieged by the League since spring\n"
        "\n"
        "## Karth\n"
        "The garrison counts 900.\n")
    write_text(w / "history.jsonl", json.dumps({
        "id": "h-000001", "about": ["karth"], "from": "90-03-01", "to": "90-03-01",
        "summary": "Karth was founded on the river Ael.",
        "description": "Settlers from the coast raised the first wall.",
        "recorded": "100-01-01", "prompt": "P-0001", "replaces": None}) + "\n")
    write_text(w / "chronicle" / "P-0001-100-01-01.md",
        "---\n"
        "prompt: P-0001\n"
        "period: {from: 100-01-01, to: 100-01-01}\n"
        "headline: The world begins\n"
        "---\n"
        "Grain fills the valleys of Testia.\n")
    return w


def pytest_addoption(parser):
    parser.addoption("--real-git", action="store_true", default=False,
                     help="run the tests on real git instead of FakeRepo; tests marked git are skipped without this option or -m")


def pytest_collection_modifyitems(config, items):
    if config.getoption("--real-git") or config.getoption("-m"):
        return
    skip = pytest.mark.skip(reason="real git; run with --real-git or -m git")
    for item in items:
        if "git" in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def repo_cls(request):
    """The Repo class this test runs on: real git for `git`-marked tests and under --real-git, else FakeRepo."""
    if request.config.getoption("--real-git") or request.node.get_closest_marker("git"):
        return Repo
    return FakeRepo


@pytest.fixture(autouse=True)
def repo_backend(repo_cls, monkeypatch):
    """Code that builds a Repo builds the test's backend. Contract tests choose their own class."""
    monkeypatch.setattr("src.gitops.Repo", repo_cls)
    monkeypatch.setattr("src.worlds.Repo", repo_cls)
    monkeypatch.setattr("src.genesis.Repo", repo_cls)
    monkeypatch.setattr("src.session.Repo", repo_cls)
    yield
    FakeRepo.reset_all()


@pytest.fixture
def git_env(tmp_path, monkeypatch):
    empty = tmp_path / "empty.gitconfig"
    empty.write_text("")
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))
    # Speed only: no fsync, no background gc/maintenance, parallel index preload.
    settings = {"core.fsync": "none", "core.fsyncObjectFiles": "false", "gc.auto": "0",
                "maintenance.auto": "false", "core.preloadindex": "true",
                "core.fsmonitor": "false", "advice.detachedHead": "false"}
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(settings)))
    for i, (k, v) in enumerate(settings.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{i}", k)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{i}", v)
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "Tester")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "tester@example.com")


@pytest.fixture
def prompts(tmp_path):
    """A prompts folder with the eight files, each saying only which one it is."""
    folder = tmp_path / "prompts"
    for kind in CALL_KINDS:
        write_text(folder / prompt_name(kind), f"KIND={kind}\n")
    for units in ("SI", "US"):
        write_text(folder / f"Units-{units}.md", f"UNITS={units}\n")
    return folder


@pytest.fixture
def settings(tmp_path, prompts, git_env):
    return Settings(worlds_home=tmp_path / "worlds", prompts_dir=prompts, logs_dir=tmp_path / "logs")


@pytest.fixture
def repo(world, tmp_path, git_env, repo_cls):
    return build_genesis_repo(repo_cls, world, tmp_path)


@pytest.fixture
def app(repo, prompts):
    """The App of the genesis repository; a test that calls a model assigns `client`."""
    return App(AppConfig(repo=repo.main, world="testia", prompts_dir=prompts), repo, None)


@pytest.fixture
def tamper(repo, tmp_path):
    return Tamper(repo, tmp_path)
