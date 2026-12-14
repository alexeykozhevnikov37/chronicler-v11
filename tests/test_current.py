from src.config import Limits
from src.current import check, header_date, ongoing

L = Limits()

GOOD = ("Current as of 431-06-30.\n\n## Ongoing\n- Karth: besieged by the League since spring\n\n"
        "## Karth\nThe garrison counts 900.\n")


def test_good():
    assert check(GOOD, "431-06-30", L) == [] and header_date(GOOD) == "431-06-30"


def test_ongoing_rows():
    assert ongoing(GOOD) == [("Karth", "besieged by the League since spring")]
    assert ongoing(GOOD.replace("## Ongoing", "## Now")) == []


def test_wrong_date():
    assert "431-07-01" in check(GOOD, "431-07-01", L)[0]
    assert header_date("## Ongoing\n") is None


def test_ongoing_must_be_the_first_section():
    assert check(GOOD.replace("## Ongoing", "## Now"), "431-06-30", L)


def test_empty_ongoing_is_valid():
    assert check("Current as of 1-01-01.\n\n## Ongoing\n", "1-01-01", L) == []


def test_line_form_length_count_and_cap():
    bad = lambda body: check("Current as of 1-01-01.\n\n## Ongoing\n" + body, "1-01-01", L)
    assert bad("- no colon here\n")
    assert bad("- a: " + "x" * 200 + "\n")
    assert bad("- a: b\n" * 21)
    assert bad("- a: b\n\n## X\n" + "x" * 40_000)
    assert bad("### Sub\n- a: b\n")
