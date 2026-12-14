from dataclasses import replace

from src.chronicle import write_entry
from src.config import Limits
from src.inputs import call_input, world_block
from src.textio import load_yaml, write_text

L = Limits()
PERIOD = {"from": "100-01-02", "to": "100-06-30"}


def section(text, title):
    """The text of one section, without its title line."""
    return text.split(f"=== {title} ===\n")[1].split("\n=== ")[0]


def step(world, **kwargs):
    kwargs = {"date": "100-01-01", "period": PERIOD, "register": 70, "rows": [], "labels": [], **kwargs}
    return call_input("step", world, kwargs.pop("limits", L), **kwargs)


def test_world_block_order(world):
    b = world_block(world)
    assert b.index("=== world.yaml ===") < b.index("=== knowledge/boundaries.md ===") < b.index(
        "=== knowledge/lands.md ===")
    assert b.startswith("=== world.yaml ===\nknown_world: false\n") and "Testia\nknown" not in b and "name: Testia" not in b
    assert b.endswith("Karth is a walled city on the river Ael.\n")


def test_step_input_sections_in_order(world):
    t = step(world, user_text="Karth falls.", rows=[{"id": "h-000001"}], labels=[("karth", 1)])
    order = ["=== call ===", "=== world_notes.md ===", "=== current.md ===", "=== chronicle ===",
             "=== user text ===", "=== history rows ===", "=== labels in use ==="]
    assert [t.index(s) for s in order] == sorted(t.index(s) for s in order)
    assert "register: 70" in t and "karth (1)" in t and "=== settled ===" not in t and "=== genesis ===" not in t
    assert load_yaml(section(t, "call")) == {"kind": "step", "date": "100-01-01", "period": PERIOD, "register": 70}
    assert section(t, "user text") == "Karth falls."
    assert load_yaml(section(t, "history rows")) == [{"id": "h-000001"}]
    assert t.endswith("=== labels in use ===\nkarth (1)\n")


def test_empty_sections_are_left_out(world):
    write_text(world / "world_notes.md", "")
    t = call_input("explore", world, replace(L, chronicle_given=0), date="100-01-01", register=50, rows=[],
                   labels=[], settled={})
    assert "period" not in t
    for title in ("world_notes.md", "chronicle", "user text", "settled", "genesis"):
        assert f"=== {title} ===" not in t
    assert section(t, "history rows") == "(none)"
    assert t.endswith("=== labels in use ===\n(none)\n")


def test_chronicle_holds_the_last_entries_given(world):
    write_entry(world, 2, "100-01-02", "100-06-30", "Second", "Two.\n")
    write_entry(world, 3, "100-07-01", "100-12-30", "Third", "Three.\n")
    t = step(world)
    assert "Grain fills" not in t and t.index("Two.") < t.index("Three.")


def test_genesis_input_has_no_history_sections(world):
    (world / "current.md").unlink()
    genesis = {"description": "A land of rivers.", "sheet": {"name": "Testia"}}
    t = call_input("genesis-world", world, L, date="100-01-01", register=50, genesis=genesis)
    assert "=== history rows ===" not in t and "=== labels in use ===" not in t
    assert "=== current.md ===" not in t
    assert load_yaml(section(t, "genesis")) == genesis


def test_settled_section_carries_inquiries_and_clarification(world):
    settled = {"inquiries": [{"question": "Who leads the League?", "answer": "Ysa"}],
               "clarification": "Karth means the city."}
    t = step(world, settled=settled)
    assert load_yaml(section(t, "settled")) == settled
    assert t.index("=== settled ===") > t.index("=== labels in use ===")
