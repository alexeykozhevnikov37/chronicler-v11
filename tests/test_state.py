from src.state import State, load_state, save_state
from src.textio import load_yaml, read_text


def test_state_round_trip(tmp_path):
    save_state(tmp_path, State("431-06-30", {"years": 0, "months": 6, "days": 0}))
    assert load_state(tmp_path) == State("431-06-30", {"years": 0, "months": 6, "days": 0})
    assert (tmp_path / "state.yaml").read_bytes().endswith(b"\n")
    assert list(load_yaml(read_text(tmp_path / "state.yaml"))) == ["date", "last_span"]


def test_state_without_a_step(world):
    assert load_state(world) == State("100-01-01", None)
    save_state(world, load_state(world))
    assert load_state(world) == State("100-01-01", None)
