import pytest
from src.calendar import *

CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
UNEVEN = Calendar([("A", 31), ("B", 30), ("C", 29)], [])

def test_parse_date():
    assert parse_date("431-06-12") == WorldDate(431, 6, 12)
    assert str(WorldDate(7, 1, 3)) == "7-01-03"
    for bad in ("Y431, Summer", "431-6-12", "431-06", ""):
        with pytest.raises(ValueError):
            parse_date(bad)

def test_parse_span():
    assert parse_span("24y") == (Span(years=24), "")
    assert parse_span("2Y6m") == (Span(years=2, months=6), "")
    assert parse_span("1d the king dies") == (Span(days=1), "the king dies")
    assert parse_span("0d a decree")[0].is_zero
    for not_span in ("6m2y", "y", "24 years", "24yx", "what happened"):
        assert parse_span(not_span) is None

def test_add_and_clamp():
    assert CAL.add(WorldDate(100, 1, 1), Span(years=24)) == WorldDate(124, 1, 1)
    assert CAL.add(WorldDate(100, 11, 15), Span(months=3)) == WorldDate(101, 2, 15)
    assert CAL.add(WorldDate(100, 12, 30), Span(days=1)) == WorldDate(101, 1, 1)
    assert UNEVEN.add(WorldDate(1, 1, 31), Span(months=1)) == WorldDate(1, 2, 30)
    assert UNEVEN.year_days == 90

def test_limits_and_period():
    s = WorldDate(100, 1, 1)
    assert within_limits(CAL, s, Span(days=1), Span(days=1), Span(years=100))
    assert not within_limits(CAL, s, Span(years=101), Span(days=1), Span(years=100))
    p = Period(s, WorldDate(100, 2, 1))
    assert not p.contains(s) and p.contains(WorldDate(100, 2, 1))

def test_from_world_and_season(world):
    from src.textio import load_yaml, read_text
    cal = Calendar.from_world(load_yaml(read_text(world / "world.yaml")))
    assert cal.year_days == 360
    assert cal.season_of(WorldDate(100, 5, 1)) == "Summer"
    assert cal.valid(WorldDate(100, 12, 30)) and not cal.valid(WorldDate(100, 12, 31))

def test_negative_year_round_trip():
    d = parse_date("-44-03-15")
    assert (d.year, d.month, d.day) == (-44, 3, 15)
    assert str(d) == "-44-03-15"

def test_year_zero_is_rejected():
    for text in ("0-01-01", "-0-01-01"):
        with pytest.raises(ValueError):
            parse_date(text)

def test_valid_across_year_one():
    assert CAL.valid(WorldDate(-44, 3, 15))
    assert not CAL.valid(WorldDate(-44, 13, 1)) and not CAL.valid(WorldDate(-44, 3, 31))
    assert not CAL.valid(WorldDate(0, 1, 1))

def test_dates_order_across_year_one():
    assert parse_date("-2-12-30") < parse_date("-1-01-01") < parse_date("1-01-01")

def test_adding_a_month_clamps_the_day():          # standard calendar
    std = Calendar(list(STANDARD_MONTHS), [])
    assert str(std.add(parse_date("431-01-31"), Span(months=1))) == "431-02-28"
