import pytest
from chronicler.config import Limits
from chronicler.entity import *

GOOD = """---
id: karth
name: Karth
aliases: [The Grain Kingdom]
type: state
status: active
region: lowlands
summary: A grain kingdom.
links:
  - {to: karth-city, rel: capital, since: 90-01-01}
refs: []
ongoing: []
as_of: 100-01-01
---
Body text.

## Recent
- Founded. evt-T1-fac-1
"""

def test_roundtrip():
    e = parse_entity(GOOD, "factions/karth.md")
    assert e.id == "karth" and e.links[0]["to"] == "karth-city" and "## Recent" in e.body
    assert parse_entity(dump_entity(e), "factions/karth.md") == e
    assert validate_entity(e, "factions/karth.md", Limits()) == []

def test_bom_and_crlf(tmp_path):
    f = tmp_path / "karth.md"
    f.write_bytes(b"\xef\xbb\xbf" + GOOD.replace("\n", "\r\n").encode())
    assert load_entity(f, "factions/karth.md") == parse_entity(GOOD, "factions/karth.md")

def test_broken_frontmatter_is_an_error_not_a_crash():
    with pytest.raises(EntityError) as x:
        parse_entity("---\nid: [unclosed\n---\nbody", "factions/bad.md")
    assert x.value.path == "factions/bad.md"
    with pytest.raises(EntityError):
        parse_entity("no frontmatter", "factions/bad.md")

def test_validation_messages():
    e = parse_entity(GOOD, "factions/karth.md")
    e.summary = "x" * 201; e.as_of = "Y100, Summer"; e.status = "ended"; e.ongoing = [{"what": "war", "since": "99-01-01"}]
    msgs = " | ".join(validate_entity(e, "factions/other.md", Limits()))
    for part in ("summary", "as_of", "id", "ongoing", "fate"):
        assert part in msgs

def test_extra_and_fate_roundtrip_and_key_order():
    text = GOOD.replace("as_of: 100-01-01\n", "as_of: 100-01-01\nfate: Fell.\nmood: grim\n")
    e = parse_entity(text, "factions/karth.md")
    assert e.fate == "Fell." and e.extra == {"mood": "grim"}
    out = dump_entity(e)
    assert out.index("as_of:") < out.index("fate:") < out.index("mood:")
    assert parse_entity(out, "factions/karth.md") == e
    assert "fate" not in dump_entity(parse_entity(GOOD, "factions/karth.md"))

def test_non_mapping_frontmatter_is_an_error():
    with pytest.raises(EntityError):
        parse_entity("---\n- a\n- b\n---\nbody", "factions/bad.md")

def test_missing_fields_status_links_and_body_words():
    e = parse_entity(GOOD, "factions/karth.md")
    e.status = "dead"; e.region = ""; e.links = [{"to": "x"}]; e.body = "w " * 451
    msgs = " | ".join(validate_entity(e, "factions/karth.md", Limits()))
    for part in ("status", "region", "link", "body"):
        assert part in msgs


@pytest.mark.parametrize("field", ["aliases", "links", "refs", "ongoing"])
def test_non_list_collection_field_is_an_error(field):
    with pytest.raises(EntityError, match=field):
        parse_entity(f"---\nid: a\nname: A\n{field}: 5\n---\n", "factions/a.md")


TRAITS = [{"what": "Its barges are grey-sailed.", "because": "the tar monopoly", "since": "90-01-01"},
          {"what": "It tithes in grain.", "because": "the lowland soil", "since": "91-01-01"}]


def _with(**kw):
    e = parse_entity(GOOD, "factions/karth.md")
    for k, v in kw.items():
        setattr(e, k, v)
    return e


def test_traits_roundtrip_in_order_between_summary_and_links():
    e = _with(traits=[dict(t) for t in TRAITS])
    text = dump_entity(e)
    assert text.index("summary:") < text.index("traits:") < text.index("links:")
    back = parse_entity(text, "factions/karth.md")
    assert back.traits == TRAITS and validate_entity(back, "factions/karth.md", Limits()) == []


def test_file_without_traits_parses_to_empty_list_and_is_valid():
    e = parse_entity(GOOD, "factions/karth.md")
    assert e.traits == [] and validate_entity(e, "factions/karth.md", Limits()) == []
    with pytest.raises(EntityError):
        parse_entity(GOOD.replace("refs: []", "traits: nope\nrefs: []"), "factions/karth.md")


def test_trait_validation_messages():
    p, L = "factions/karth.md", Limits()
    four = [dict(TRAITS[0])] * (L.traits_max + 1)
    assert f"{p}: traits has {L.traits_max + 1} items, over {L.traits_max}" in validate_entity(_with(traits=four), p, L)
    m = validate_entity(_with(traits=[{"what": "x", "since": "90-01-01"}]), p, L)
    assert f"{p}: trait 0 is missing 'because'" in m
    m = validate_entity(_with(traits=[{"what": "x", "because": "y", "since": "soon"}]), p, L)
    assert any("trait 0 since 'soon' is not a Y-MM-DD date" in x for x in m)
    assert f"{p}: trait 0 is not a mapping" in validate_entity(_with(traits=["plain string"]), p, L)
    long = [{"what": "x" * (L.summary_chars + 1), "because": "y", "since": "90-01-01"}]
    assert any("trait 0 what is" in x for x in validate_entity(_with(traits=long), p, L))
