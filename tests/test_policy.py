import pytest
from chronicler.policy import *

def test_normalize():
    assert normalize_path("factions\\karth.md") == "factions/karth.md"
    assert normalize_path("./canon/general.md") == "canon/general.md"
    for bad in ("", "../x", "factions/../../x", "/etc/passwd", "C:\\x", "C:/x", "factions/", "factions\\..\\..\\x"):
        with pytest.raises(PathError):
            normalize_path(bad)

def test_read_policy():
    assert can_read("economy", "factions/karth.md") and can_read("economy", "canon/economy.md")
    assert can_read("economy", "technology/factions.yaml")          # in the matrix
    assert not can_read("economy", "technology/conflicts.yaml")     # not in the matrix
    assert not can_read("economy", "canon/factions.md")
    for hidden in ("state.yaml", "inbox.yaml", "index.yaml", "world_notes.md", "ticks/0001.md",
                   "chronicle/x.md", "genesis/premise.md", "_archive/factions/velm.md", "factions/sub/x.md"):
        assert not can_read("economy", hidden)
    assert can_read("continuity", "_archive/factions/velm.md") and can_read("continuity", "canon/factions.md")
    assert not can_read("continuity", "state.yaml")

def test_write_policy_and_classify():
    assert can_write("conflict", "conflicts/war.md") and can_write("conflict", "technology/conflicts.yaml")
    assert not can_write("conflict", "factions/karth.md") and not can_write("environment", "technology/general.yaml")
    assert not can_write("factions", "world.yaml") and not can_write("factions", "canon/factions.md")
    assert can_write("continuity", "canon/factions.md") and can_write("continuity", "technology/general.yaml")
    assert not can_write("continuity", "factions/karth.md") and not can_write("continuity", "technology/factions.yaml")
    assert classify("factions", "factions/karth.md") == "own" and classify("factions", "population/karth-city.md") == "foreign"
    assert classify("continuity", "_archive/factions/velm.md") == "archive"


def test_normalize_extra_rejections():
    for bad in ("C:x", "//server/share", r"\\server\share", "a//b", "a/./b", "a\0b"):
        with pytest.raises(PathError):
            normalize_path(bad)


def test_population_and_conflict_have_no_canon_file():
    from chronicler.roles import ROLES
    for r in ROLES:
        assert classify(r, "canon/population.md") is None and classify(r, "canon/conflicts.md") is None
    assert not can_write("continuity", "canon/population.md")
    assert can_write("continuity", "canon/economy.md")


def test_continuity_reads_all_technology_and_canon():
    assert can_read("continuity", "technology/conflicts.yaml") and can_read("continuity", "canon/factions.md")
    assert can_read("conflict", "canon/general.md") and not can_read("conflict", "canon/economy.md")
    assert not can_read("economy", "technology/x/y.yaml")


def test_normalize_rejects_windows_names():
    for bad in ("factions/CON.md", "factions/nul.md", "factions/aux.md", "factions/Com1.md",
                "factions/lpt9.txt.md", "factions/k*.md", "factions/a?.md", 'factions/a"b.md',
                "factions/a<b>.md", "factions/a|b.md", "factions/a:b.md", "factions/a\x01.md",
                "factions/a.md.", "factions/a.md ", "con/x.md"):
        with pytest.raises(PathError):
            normalize_path(bad)
    assert normalize_path("factions/console.md") == "factions/console.md"


def test_observations_access():
    assert can_read("economy", "observations/population.md")
    assert can_write("economy", "observations/economy.md")
    assert not can_write("economy", "observations/population.md")
    assert can_write("conflict", "observations/conflicts.md")
    assert classify("economy", "observations/economy.md") == "observations"
    for path in ("observations/economy.md", "observations/conflicts.md"):
        assert not can_read("continuity", path) and not can_write("continuity", path)
    assert classify("economy", "observations/notes.md") is None
    assert not can_read("economy", "observations/notes.md")


def test_reports_access():
    assert classify("economy", "reports/economy.md") == "reports"
    assert can_read("economy", "reports/economy.md") and can_read("economy", "reports/factions.md")
    for role in ("economy", "factions", "continuity"):
        assert not can_write(role, "reports/economy.md")
    assert not can_read("continuity", "reports/economy.md")
    assert classify("economy", "reports/notes.md") is None


def test_explore_reads_chronicle_and_own_archive():
    paths = ("chronicle/P-0001-100-01-01.md", "_archive/economy/x.md")
    for p in paths:
        assert can_read("economy", p, "explore") and not can_read("economy", p)
    assert classify("economy", "chronicle/P-0001-100-01-01.md") == "chronicle"
    for p in ("_archive/factions/x.md", "ticks/0001.md"):
        assert not can_read("economy", p, "explore")
    assert not can_read("continuity", "chronicle/P-0001-100-01-01.md", "explore")
    assert not can_write("economy", "chronicle/P-0001-100-01-01.md")
