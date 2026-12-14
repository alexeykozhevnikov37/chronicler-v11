import pytest

from chronicler.chron import KINDS, prompt_path
from chronicler.config import DEFAULT_MODELS, AppConfig
from chronicler.gitops import Repo
from chronicler.prompts import role_prompt_name
from chronicler.roles import ROLES
from chronicler.textio import dump_yaml, write_text
from tests.fake_repo import FakeRepo
from tests.repo_builders import Tamper, build_genesis_repo


def _entity(fm: dict, body: str) -> str:
    return "---\n" + dump_yaml(fm) + "---\n" + body


def _ent(id, name, type_, region, summary, links, ongoing, aliases=(), body=""):
    return _entity(
        {
            "id": id, "name": name, "aliases": list(aliases), "type": type_,
            "status": "active", "region": region, "summary": summary,
            "links": links, "refs": [], "ongoing": ongoing, "as_of": "100-01-01",
        },
        body or f"{name} stands as it has for years.\n\n## Recent\n- Nothing of note. (e-0)\n",
    )


@pytest.fixture
def world(tmp_path):
    w = tmp_path / "worlds" / "testia"
    months = [{"name": f"M{i:02d}", "days": 30} for i in range(1, 13)]
    seasons = [
        {"name": n, "months": [f"M{i:02d}" for i in range(s, s + 3)]}
        for n, s in (("Spring", 1), ("Summer", 4), ("Autumn", 7), ("Winter", 10))
    ]
    write_text(w / "world.yaml", dump_yaml({
        "name": "Testia", "magic": "low",
        "start_date": "100-01-01",
        "calendar": {"months": months, "seasons": seasons},
        "special_rules": [],
    }))
    write_text(w / "world_notes.md", "")
    write_text(w / "state.yaml", dump_yaml({
        "date": "100-01-01", "open_threads": "", "last_tick_digest": "",
        "narration": "", "texture_pool": [], "schedule": [], "paused": None,
        "counters": {"tick": 1, "decree": 1, "inquiry": 1},
    }))
    write_text(w / "inbox.yaml", "[]\n")
    write_text(w / "canon" / "general.md",
        "# General canon\n\n## World\n"
        "- [c-1] (about: karth) Grain is the wealth of the lowlands. (source: genesis)\n\n"
        "## Boundaries\n"
        "- [b-1] (about: velm) TRIPWIRE: who rules the highlands is unknown. (source: genesis)\n\n"
        "## Decrees\n"
        "- [d-1] (about: karth) Tithes are paid in grain. (source: D-1)\n")
    write_text(w / "canon" / "factions.md",
        "# Factions canon\n\n- [f-1] (about: karth) Karth is ruled by a council. (source: genesis)\n")
    write_text(w / "technology" / "general.yaml", dump_yaml([
        {"id": "t-bronze", "name": "Bronze", "status": "common", "known_by": ["karth"],
         "since": "0-01-01", "requires": [], "notes": "Basic alloy."}]))
    write_text(w / "technology" / "factions.yaml", dump_yaml([
        {"id": "t-council", "name": "Council rule", "status": "common", "known_by": ["karth"],
         "since": "0-01-01", "requires": [], "notes": "Rule by elders."}]))
    write_text(w / "factions" / "karth.md", _ent(
        "karth", "Karth", "state", "lowlands", "A grain kingdom of the lowlands.",
        [{"to": "karth-city", "rel": "capital", "since": "90-01-01"}], [],
        aliases=["The Grain Kingdom"]))
    write_text(w / "factions" / "velm.md", _ent(
        "velm", "Velm", "state", "highlands", "A mountain hold.", [], []))
    write_text(w / "population" / "karth-city.md", _ent(
        "karth-city", "Karth City", "city", "lowlands", "About 20,000 people.", [], []))
    write_text(w / "conflicts" / "border-feud.md", _ent(
        "border-feud", "Border Feud", "feud", "lowlands", "Raids on the border.",
        [{"to": "karth", "rel": "party", "since": "99-01-01"}],
        [{"what": "raids", "since": "99-01-01"}]))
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
    """Every module that builds a Repo builds the test's backend. Contract tests choose their own class."""
    for mod in ("gitops", "session", "genesis", "worlds"):
        monkeypatch.setattr(f"chronicler.{mod}.Repo", repo_cls)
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
def repo(world, tmp_path, git_env, repo_cls):
    return build_genesis_repo(repo_cls, world, tmp_path)


@pytest.fixture
def tamper(repo, tmp_path):
    return Tamper(repo, tmp_path)


@pytest.fixture
def prompts(tmp_path):
    d = tmp_path / "prompts"
    d.mkdir()
    for r in ROLES:
        (d / role_prompt_name(r)).write_text(f"ROLE={r}\n", encoding="utf-8")
    (d / "Domain-explore-prompt.md").write_text("ROLE=domain EXPLORE\n", encoding="utf-8")
    (d / "Continuity-preflight-prompt.md").write_text("ROLE=continuity PREFLIGHT\n", encoding="utf-8")
    for k in KINDS:
        prompt_path(d, k).write_text(f"ROLE=chronicler KIND={k}\n", encoding="utf-8")
    for u in ("SI", "US"):
        (d / f"Units-{u}.md").write_text(f"UNITS={u}\n", encoding="utf-8")
    return d


@pytest.fixture
def tones(tmp_path):
    d = tmp_path / "tone"
    d.mkdir()
    return d


@pytest.fixture
def app(repo, prompts, tones):
    from chronicler.tick import App

    cfg = AppConfig(repo=repo.main, agent=repo.agent, world="testia", prompts_dir=prompts,
                    models=dict(DEFAULT_MODELS), tone_dir=tones)
    return App(cfg, repo, None)


@pytest.fixture
def settings(tmp_path, prompts, tones, git_env):
    from chronicler.config import Settings

    return Settings(worlds_home=tmp_path / "home", prompts_dir=prompts, logs_dir=tmp_path / "logs", tone_dir=tones)
