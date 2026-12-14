from dataclasses import replace

import pytest

from src.calendar import Calendar, parse_date
from src.config import Limits
from src.history import (PENDING, READS, Entry, append, check_new, clear_pending, commit_reads, defer_reads, find,
                         label_occurs, labels, load, load_reads, parse, prefetch, replaced)

L = Limits()
CAL = Calendar([(f"M{i:02d}", 30) for i in range(1, 13)], [])
TODAY = parse_date("100-01-01")
RAW = {"about": ["karth"], "from": "95-01-01", "to": "95-02-01", "summary": "The wall of Karth fell.",
       "description": "The League broke through at the river gate.", "replaces": None}


def E(n, about, frm, to, prompt=1, replaces=None):
    return Entry(id=f"h-00000{n}", about=about, from_=frm, to=to, summary=f"summary {n}",
                 description=f"description {n}", recorded="100-01-01", prompt=f"P-{prompt:04d}", replaces=replaces)


def test_entry_json_key_order_and_unicode():
    e = E(1, ["karth"], None, "90-03-01")
    e.summary = "Élan"
    assert e.to_json().startswith(
        '{"id": "h-000001", "about": ["karth"], "from": null, "to": "90-03-01", "summary": "Élan"')


def test_row():
    assert E(1, ["karth"], None, "90-03-01").row() == {
        "id": "h-000001", "about": ["karth"], "from": None, "to": "90-03-01", "summary": "summary 1"}


def test_parse_reads_back_what_to_json_writes():
    es = [E(1, ["a"], None, "-44-03-15"), E(2, ["b"], "1-01-01", "1-01-01", replaces="h-000001")]
    es[0].description = "one line"
    assert parse("".join(e.to_json() + "\n" for e in es)) == es
    assert parse("") == []


@pytest.mark.parametrize("line", [
    "", "not json", "[]", '{"id": "h-000002"}',
    E(2, ["a"], None, "1-01-01").to_json().replace('"1-01-01"', '"soon"'),
    E(2, ["a"], None, "1-01-01").to_json().replace('["a"]', '"a"')])
def test_parse_names_the_bad_line(line):
    good = E(1, ["a"], None, "1-01-01").to_json()
    with pytest.raises(ValueError, match="line 2"):
        parse(f"{good}\n{line}\n{good}\n")


def test_append_numbers_after_the_last_line(world):
    ids = append(world, [RAW, RAW], "100-06-30", 2)
    assert ids == ["h-000002", "h-000003"]
    assert load(world)[-1].prompt == "P-0002" and load(world)[-1].recorded == "100-06-30"


def test_append_to_an_empty_history(world):
    (world / "history.jsonl").write_bytes(b"")
    assert append(world, [RAW], "100-06-30", 2) == ["h-000001"]
    assert (world / "history.jsonl").read_bytes().count(b"\n") == 1


@pytest.mark.parametrize("change", [
    lambda b: b.replace(b"\n", b"\r\n"), lambda b: b"\xef\xbb\xbf" + b, lambda b: b.rstrip(b"\n")],
    ids=["crlf", "bom", "no-final-newline"])
def test_append_leaves_the_bytes_already_there(world, change):
    path = world / "history.jsonl"
    before = change(path.read_bytes())
    path.write_bytes(before)
    assert append(world, [RAW], "100-06-30", 2) == ["h-000002"]
    after = path.read_bytes()
    assert after.startswith(before) and after.endswith(b"\n")
    assert [e.id for e in load(world)] == ["h-000001", "h-000002"]


def test_check_new_good():
    assert check_new([RAW], [], CAL, TODAY, L) == []


@pytest.mark.parametrize("patch", [
    {"about": []}, {"about": ["a"] * 9}, {"about": ["Karth"]}, {"about": ["a" * 41]}, {"about": ["-a"]},
    {"to": "100-13-01"}, {"from": "95-01-01", "to": "94-01-01"}, {"to": "100-01-02"},
    {"summary": ""}, {"summary": "x" * 151}, {"summary": "a\nb"}, {"description": "x" * 1001},
    {"replaces": "h-000099"},
    {"description": None}, {"description": ["x"]}, {"summary": ["x"]}, {"summary": 5}, {"about": "karth"},
    {"about": 3}, {"about": [1]}, {"to": None}, {"from": 5}, {"replaces": ["h-000001"]},
    {"summary": "\ud800"}, {"description": "\ud800"}, {"about": ["\ud800"]}, {"replaces": "\ud800"}])
def test_check_new_bad(patch):
    errors = check_new([{**RAW, **patch}], [], CAL, TODAY, L)
    assert errors[0].startswith("entry 1: ")
    "".join(errors).encode("utf-8")   # they go back to the model


@pytest.mark.parametrize("raw", [None, "entry", 3, [RAW],
                                 {k: v for k, v in RAW.items() if k != "description"}])
def test_check_new_bad_shape(raw):
    errors = check_new([RAW, raw], [], CAL, TODAY, L)
    assert errors and all(e.startswith("entry 2: ") for e in errors)


def test_negative_from_is_valid():
    assert check_new([{**RAW, "from": "-44-03-15"}], [], CAL, TODAY, L) == []


def test_replaces_must_name_the_newest_of_a_chain():
    old, new = E(1, ["a"], None, "1-01-01"), E(2, ["a"], None, "1-01-01", replaces="h-000001")
    assert replaced([old, new]) == {"h-000001"}
    assert check_new([{**RAW, "replaces": "h-000001"}], [old, new], CAL, TODAY, L)
    assert check_new([{**RAW, "replaces": "h-000002"}], [old, new], CAL, TODAY, L) == []
    assert check_new([{**RAW, "replaces": "h-000002"}] * 2, [old, new], CAL, TODAY, L)[0].startswith("entry 2: ")


def test_find_filters_order_and_left_out():
    es = [E(1, ["karth"], "10-01-01", "20-01-01"), E(2, ["trade"], None, "15-01-01"),
          E(3, ["karth", "trade"], "30-01-01", "30-01-01")]
    assert [e.id for e in find(es, CAL, about=["karth"], limit=50)[0]] == ["h-000003", "h-000001"]
    assert [e.id for e in find(es, CAL, from_="21-01-01", limit=50)[0]] == ["h-000003"]
    assert [e.id for e in find(es, CAL, to="12-01-01", limit=50)[0]] == ["h-000001", "h-000002"]  # null from reaches back
    assert find(es, CAL, about=["karth", "trade"], limit=1) == ([es[2]], 2)


def test_find_ties_go_to_the_higher_id():
    es = [E(1, ["a"], None, "1-01-01"), E(2, ["a"], None, "1-01-01")]
    assert find(es, CAL, about=["a"], limit=50)[0] == [es[1], es[0]]


def test_find_text_all_words_any_case_and_skips_replaced():
    es = [E(1, ["a"], None, "1-01-01"), E(2, ["a"], None, "2-01-01"),
          E(3, ["a"], None, "3-01-01", replaces="h-000001")]
    es[0].summary = es[2].summary = "Salt trade opens"
    es[2].description = "Barges on the AEL."
    es[1].summary = "Salt tax"
    assert find(es, CAL, text="ael SALT", limit=50) == ([es[2]], 0)
    assert find(es, CAL, text="salt", limit=50)[0] == [es[2], es[1]]


def test_labels_most_used_first():
    es = [E(1, ["b", "a"], None, "1-01-01"), E(2, ["b"], None, "1-01-01")]
    assert labels(es, 300) == [("b", 2), ("a", 1)]
    assert labels(es, 1) == [("b", 2)]


def test_label_occurs_whole_words_hyphen_or_space():            # Review Focus 4
    assert all(label_occurs("grey-fever", t) for t in ["The Grey Fever spreads", "grey-fever", "GREY FEVER!"])
    assert not label_occurs("karth", "Karthage burns") and not label_occurs("grey-fever", "grey, fever")
    assert label_occurs("karth", "- Karth: besieged")


def test_prefetch_order_dedup_and_cap():
    es = [E(1, ["karth"], None, "5-01-01", prompt=1), E(2, ["trade"], None, "6-01-01", prompt=7),
          E(3, ["salt"], None, "7-01-01", prompt=2), E(4, ["karth"], None, "9-01-01", prompt=7)]
    got = prefetch(es, {"h-000003": 5, "h-000001": 9}, ["Karth is besieged"], [5, 6, 7], L)
    assert [e.id for e in got] == ["h-000004", "h-000001", "h-000002", "h-000003"]
    assert len(prefetch(es, {}, ["karth trade salt"], [], replace(L, history_prefetch=2))) == 2


def test_prefetch_leaves_out_replaced():
    es = [E(1, ["karth"], None, "5-01-01"), E(2, ["karth"], None, "5-01-01", replaces="h-000001")]
    assert prefetch(es, {"h-000001": 3}, ["karth"], [1], L) == [es[1]]


def test_read_counts_commit_and_defer(world, tmp_path):
    local = tmp_path / "local"
    local.mkdir()
    defer_reads(local, ["h-000001"])
    defer_reads(local, ["h-000001", "h-000002"])
    commit_reads(world, local, ["h-000002"])
    assert load_reads(world) == {"h-000001": 2, "h-000002": 2}
    clear_pending(local)
    assert not (local / PENDING).exists()
    clear_pending(local)   # nothing left to clear


def test_pending_reads_survive_a_commit_that_fails(world, tmp_path):
    commit_reads(world, tmp_path, ["h-000001"])
    committed = (world / READS).read_bytes()
    defer_reads(tmp_path, ["h-000002"])
    commit_reads(world, tmp_path, ["h-000001"])
    (world / READS).write_bytes(committed)   # the reset after the failed commit
    commit_reads(world, tmp_path, ["h-000001"])
    assert load_reads(world) == {"h-000001": 2, "h-000002": 1}


def test_commit_reads_writes_sorted_by_id(world, tmp_path):
    commit_reads(world, tmp_path, ["h-000002"])
    commit_reads(world, tmp_path, ["h-000001"])
    assert (world / READS).read_text(encoding="utf-8") == "h-000001: 1\nh-000002: 1\n"


def test_commit_reads_writes_nothing_when_there_are_none(world, tmp_path):
    commit_reads(world, tmp_path, [])
    assert load_reads(world) == {} and not (world / READS).exists()
