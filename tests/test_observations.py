from chronicler.config import Limits
from chronicler.observations import (Observations, changed_rows, parse_observations, path_of,
                                     render_observations, validate_observations)


def test_path_of():
    assert path_of("economy") == "observations/economy.md"
    assert path_of("conflict") == "observations/conflicts.md"


def test_round_trip():
    text = render_observations("431-06-30", ["A.", "B."])
    assert text.startswith("The following observations are true on 431-06-30.\n\n- A.\n")
    assert text.endswith("\n")
    o = parse_observations(text)
    assert o.date == "431-06-30"
    assert o.lines == ["A.", "B."]
    assert o.errors == []


def test_bad_header_and_bad_line():
    assert len(parse_observations("Some other sentence.\n\n- A.\n").errors) == 1
    assert len(parse_observations("The following observations are true on 431-6-30.\n\n- A.\n").errors) == 1
    bad = parse_observations("The following observations are true on 431-06-30.\n\nA line.\n")
    assert len(bad.errors) == 1


def test_caps():
    limits = Limits()
    many = Observations("431-06-30", ["x."] * (limits.observations_max + 1), [])
    assert validate_observations(many, limits)
    long = Observations("431-06-30", ["x" * (limits.observation_chars + 1)], [])
    assert validate_observations(long, limits)
    ok = Observations("431-06-30", ["x" * limits.observation_chars] * limits.observations_max, [])
    assert validate_observations(ok, limits) == []


def _o(*lines):
    return Observations("431-06-30", list(lines), [])


def test_changed_rows():
    assert changed_rows(_o("A.", "B."), _o("A.", "B.", "C.")) == 1
    assert changed_rows(_o("A.", "B."), _o("A.", "B2.")) == 1
    assert changed_rows(_o("A.", "B."), _o("A2.", "B2.")) == 2
    assert changed_rows(_o("A.", "B."), _o("A.")) == 1
    assert changed_rows(_o("A.", "B."), _o("B.", "A.")) == 0
