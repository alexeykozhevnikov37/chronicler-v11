import pytest

from src import history
from src.calendar import Calendar, parse_date
from src.config import Limits
from src.lint import lint_tree
from src.textio import read_text, write_text
from src.tools import WorldTools
from tests.test_tools import link_folder, outside_of

L = Limits()
CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
NOTES = "- [n-01] Name new towns after rivers. (source: P-0001)\n"
RAW = {"about": ["karth"], "from": "100-01-01", "to": "100-01-01", "summary": "The siege of Karth began.",
       "description": "The League closed the river."}
LINKED = "a link leads it away from its place in the world"


def lint(repo, notes_text=NOTES):
    return lint_tree(repo.main, repo, "P-0001", L, CAL, current_date="100-01-01", today="100-01-01",
                     notes_text=notes_text)


def edit(repo, path, old, new):
    text = read_text(repo.main / path)
    assert old in text
    write_text(repo.main / path, text.replace(old, new))


def add_lines(repo, *lines):
    path = repo.main / "history.jsonl"
    path.write_bytes(path.read_bytes() + "".join(x + "\n" for x in lines).encode("utf-8"))


def entry(number, **fields):
    return history.Entry(**{"id": f"h-{number:06d}", "about": ["karth"], "from_": "100-01-01", "to": "100-01-01",
                            "summary": "A thing happened.", "description": "", "recorded": "100-01-01",
                            "prompt": "P-0002", **fields}).to_json()


def test_clean_tree(repo):
    assert lint(repo) == []


@pytest.mark.parametrize("path", ["world.yaml", "state.yaml", "history_reads.yaml", "genesis/premise.md",
                                  "chronicle/P-0001-100-01-01.md", "world_notes.md"])
def test_protected_files(repo, path):
    write_text(repo.main / path, "x\n")
    assert lint(repo) == [f"{path}: this file is written by the application only"]


def test_a_deleted_protected_file(repo):
    (repo.main / "state.yaml").unlink()
    (repo.main / "world_notes.md").unlink()
    assert lint(repo) == ["state.yaml: this file is written by the application only",
                          "world_notes.md: this file is written by the application only"]


def test_notes_the_app_wrote_before_the_call(repo):
    notes = NOTES + "- [n-02] Dwell on trade. (source: P-0002)\n"
    write_text(repo.main / "world_notes.md", notes)
    assert repo.changed_paths("P-0001") == ["world_notes.md"]
    assert lint(repo, notes) == []


def test_stray_file(repo):
    write_text(repo.main / "notes.txt", "x\n")
    assert lint(repo) == ["notes.txt: not a file of the world"]


def test_missing_final_newline_and_cr(repo):
    (repo.main / "knowledge/lands.md").write_bytes(b"# Lands\r\nThe regions.\r\n")
    (repo.main / "current.md").write_bytes(b"Current as of 100-01-01.\n\n## Ongoing")
    assert lint(repo) == ["current.md: the file does not end with a newline",
                          "knowledge/lands.md: the file has '\\r' line ends, use '\\n'"]


def test_knowledge_and_current_errors_are_reported_with_paths(repo):
    write_text(repo.main / "knowledge/new.md", "no title\n")
    edit(repo, "current.md", "100-01-01", "100-02-01")
    errors = lint(repo)
    assert all(e.startswith(("knowledge/new.md: ", "current.md: ")) for e in errors)
    assert errors[0].startswith("knowledge/new.md: ") and errors[-1].startswith("current.md: ")


def test_boundaries_deleted(repo):
    (repo.main / "knowledge/boundaries.md").unlink()
    assert lint(repo) == ["knowledge/boundaries.md: the file is missing and cannot be deleted"]


def test_current_missing(repo):
    (repo.main / "current.md").unlink()
    assert lint(repo) == ["current.md: missing"]


def test_history_missing(repo):
    (repo.main / "history.jsonl").unlink()
    assert lint(repo) == ["history.jsonl: missing"]


def test_history_line_changed_or_removed(repo):
    edit(repo, "history.jsonl", "founded", "razed")
    assert lint(repo) == ["history.jsonl: earlier lines were changed"]
    write_text(repo.main / "history.jsonl", "")
    assert lint(repo) == ["history.jsonl: earlier lines were changed"]


@pytest.mark.parametrize("line, said", [
    ("not json", "line 2: "),
    ("", "line 2: "),
    ("[" * 100_000, "line 2: "),
    (entry(3), "h-000002"),
    (entry(2, to="100-02-01", from_=None), "after the current date"),
    (entry(2, replaces="h-000009"), "h-000009"),
    (entry(2, about=[]), "labels"),
])
def test_history_added_line_invalid(repo, line, said):
    add_lines(repo, line)
    errors = lint(repo)
    assert len(errors) == 1 and errors[0].startswith("history.jsonl: line 2: ") and said in errors[0]


def test_history_replaced_twice(repo):
    add_lines(repo, entry(2, replaces="h-000001"), entry(3, replaces="h-000001"))
    errors = lint(repo)
    assert len(errors) == 1 and errors[0].startswith("history.jsonl: line 3: ") and "already replaced" in errors[0]


def test_history_valid_append(repo):
    history.append(repo.main, [RAW], "100-01-01", 2)
    assert lint(repo) == []


def test_history_entry_replaced_in_the_same_prompt(repo):
    """Two `history_add` calls of one prompt: the second may correct what the first added."""
    tools = WorldTools(repo.main, "step", L, CAL, parse_date("100-01-01"), 2)
    tools.call("history_add", {"entries": [RAW]})
    tools.call("history_add", {"entries": [{**RAW, "replaces": "h-000002"}]})
    assert lint(repo) == []


@pytest.mark.parametrize("path", ["knowledge/lands.md", "knowledge/boundaries.md", "current.md",
                                  "history.jsonl"])
def test_not_utf8(repo, path):
    file = repo.main / path
    file.write_bytes(file.read_bytes() + b"\xff\n")
    assert lint(repo) == [f"{path}: not UTF-8 text"]


def test_a_folder_in_the_place_of_a_file(repo):
    (repo.main / "current.md").unlink()
    write_text(repo.main / "current.md" / "x.md", "x\n")
    assert lint(repo) == ["current.md/x.md: not a file of the world", "current.md: missing"]


def test_a_linked_knowledge_folder(repo):
    outside_of(repo.main, "knowledge")
    errors = lint(repo)
    assert f"knowledge/lands.md: {LINKED}" in errors and f"knowledge/boundaries.md: {LINKED}" in errors


def test_a_link_in_the_place_of_a_file(repo, tmp_path):
    (tmp_path / "outside").mkdir()
    (repo.main / "current.md").unlink()
    link_folder(repo.main / "current.md", tmp_path / "outside")
    assert f"current.md: {LINKED}" in lint(repo)
