import pytest

from src.config import Limits
from src.knowledge import (BOUNDARIES, EMPTY_BOUNDARIES, Boundary, check_base, check_file, description, is_path,
                           parse_boundaries, paths)
from src.textio import write_text

L = Limits()


def test_names():
    assert is_path("knowledge/grey-fever2.md")
    assert not any(map(is_path, ["knowledge/Karth.md", "knowledge/a/b.md", "knowledge/x.txt", "current.md",
                                 "knowledge/.md"]))


@pytest.mark.parametrize("stem", ["con", "prn", "aux", "nul", "com0", "com9", "lpt0", "lpt9"])
def test_windows_device_names_are_no_paths(stem):
    assert not is_path(f"knowledge/{stem}.md") and is_path(f"knowledge/{stem}-x.md")


def test_names_that_only_look_like_devices():
    assert all(map(is_path, ["knowledge/com.md", "knowledge/com10.md", "knowledge/console.md"]))


def test_paths_and_description(tmp_path):
    assert paths(tmp_path) == []
    for name in ("b.md", "a.md", "Bad.md", "x.txt"):
        write_text(tmp_path / "knowledge" / name, "# A\nWhat it covers.\n")
    assert paths(tmp_path) == ["knowledge/a.md", "knowledge/b.md"]
    assert description("# A\nWhat it covers.\n\nText.\n") == "What it covers."
    assert description("# A\n") == ""


def test_good_file_has_no_errors():
    assert check_file("knowledge/lands.md", "# Lands\nThe regions.\n\nText.\n", L) == []


def test_head_lines():
    assert "first line" in check_file("knowledge/a.md", "Lands\nx\n", L)[0]
    assert "second line" in check_file("knowledge/a.md", "# A\n\nbody\n", L)[0]
    assert "second line" in check_file("knowledge/a.md", "# A\n## B\n", L)[0]
    assert "200" in check_file("knowledge/a.md", "# A\n" + "d" * 201 + "\n", L)[0]


def test_file_cap():
    errors = check_file("knowledge/a.md", "# A\nd\n" + "x" * 20_000, L)
    assert errors and errors[0].startswith("knowledge/a.md: ")


def test_boundaries_form_duplicates_and_cap():
    head = EMPTY_BOUNDARIES + "\n"
    assert check_file(BOUNDARIES, head + "- [b-01] The far north\n", L) == []
    assert check_file(BOUNDARIES, head + "- the far north\n", L)
    assert check_file(BOUNDARIES, head + "- [b-01] a\n- [b-01] b\n", L)
    assert check_file(BOUNDARIES, head + "".join(f"- [b-{i:02d}] x\n" for i in range(1, 17)), L)
    assert parse_boundaries(head + "- [b-02] The far north\n") == [Boundary("b-02", "The far north")]


def test_boundary_on_the_description_line():
    errors = check_file(BOUNDARIES, "# Boundaries\n- [b-01] The north\n- [b-02] The sea\n", L)
    assert errors and errors[0].startswith(BOUNDARIES + ": ") and "second line" in errors[0]


def test_base_caps_and_missing_boundaries():
    ok = {BOUNDARIES: EMPTY_BOUNDARIES}
    assert check_base(ok, L) == []
    assert any("boundaries.md" in e for e in check_base({"knowledge/a.md": "# A\nd\n"}, L))
    assert any("40" in e for e in check_base({**ok, **{f"knowledge/f{i}.md": "# A\nd\n" for i in range(40)}}, L))
    big = {f"knowledge/f{i}.md": "# A\nd\n" + "x" * 19_000 for i in range(11)}
    assert any("200000" in e or "200,000" in e for e in check_base({**ok, **big}, L))
