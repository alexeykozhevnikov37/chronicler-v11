from src.chronicle import last_texts, narrative_of, path_of, write_entry
from src.textio import load_yaml, read_text


def test_path_of():
    assert path_of(2, "431-06-30") == "chronicle/P-0002-431-06-30.md"


def test_entry_file(world):
    p = write_entry(world, 2, "100-01-02", "100-06-30", "The siege breaks: a hard year", "The League withdrew.\n")
    assert p == "chronicle/P-0002-100-06-30.md"
    fm = load_yaml(read_text(world / p).split("---\n")[1])
    assert fm == {"prompt": "P-0002", "period": {"from": "100-01-02", "to": "100-06-30"},
                  "headline": "The siege breaks: a hard year"}
    assert narrative_of(world, 2) == "The League withdrew.\n" and narrative_of(world, 9) is None


def test_narrative_is_written_with_unix_line_ends_and_one_final_newline(world):
    p = write_entry(world, 2, "100-01-02", "100-06-30", "Peace", "One.\r\n\r\n---\r\nTwo.")
    assert b"\r" not in (world / p).read_bytes()
    assert narrative_of(world, 2) == "One.\n\n---\nTwo.\n"


def test_last_texts_oldest_first(world):
    second = write_entry(world, 2, "100-01-02", "100-06-30", "Second", "Two.\n")
    third = write_entry(world, 3, "100-07-01", "100-12-30", "Third", "Three.\n")
    assert last_texts(world, 2) == [read_text(world / second), read_text(world / third)]
    assert len(last_texts(world, 9)) == 3 and last_texts(world, 0) == []


def test_last_texts_follows_the_prompt_number(world):
    late = write_entry(world, 10000, "101-01-02", "101-06-30", "Late", "Late.\n")
    write_entry(world, 9999, "100-07-01", "101-01-01", "Early", "Early.\n")
    assert last_texts(world, 1) == [read_text(world / late)]
