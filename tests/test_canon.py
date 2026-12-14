from chronicler.canon import *
from chronicler.calendar import WorldDate
from chronicler.config import Limits

G = """## World
- [c-1] (about: karth) Karth holds the lowlands. (source: genesis)
## Boundaries
- [b-1] (about: ) What lies past the sea is undefined. TRIPWIRE: any voyage beyond the Grey Sea (source: genesis)
## Decrees
- [d-1] (about: karth, velm) No war between Karth and Velm. (source: D-0001) [until: 120-01-01]
- this line is malformed
"""

def test_parse_general():
    f = parse_canon(G, general=True)
    assert [l.id for l in f.sections["world"]] == ["c-1"]
    assert f.sections["boundaries"][0].tripwire == "any voyage beyond the Grey Sea"
    d = f.sections["decrees"][0]
    assert d.about == ["karth", "velm"] and d.until == "120-01-01" and d.source == "D-0001"
    assert len(f.errors) == 1

def test_expiry_orphans_caps():
    f = parse_canon(G, general=True)
    assert expired(f, WorldDate(121, 1, 1)) == ["d-1"] and expired(f, WorldDate(119, 1, 1)) == []
    assert orphaned(f, {"velm"}) == ["c-1"]
    many = "## World\n" + "".join(f"- [c-{i}] (about: ) x (source: s)\n" for i in range(41))
    assert any("40" in m for m in check_caps(parse_canon(many, True), True, Limits()))
    long = "- [c-1] (about: ) " + "x" * Limits().canon_line_chars + " (source: s)\n"
    assert check_caps(parse_canon(long, False), False, Limits())

def test_extras():
    f = parse_canon("junk\n- stray\n## Nope\n- also stray\n## World\n- [c-1] (about: ) x (source: s)\n", True)
    assert len(f.errors) == 2 and len(f.all_lines()) == 1
    a = parse_canon("- [c-1] (about: ) x (source: s)\n", False)
    b = parse_canon("- [c-1] (about: ) y (source: s)\n- [c-2] (about: ) z (source: s)\n", False)
    assert duplicate_ids({"a": a, "b": b}) == ["c-1"]

def test_bad_until_is_format_error():
    f = parse_canon("- [c-1] (about: ) x (source: s) [until: soon]\n", False)
    assert f.errors and not f.all_lines()
    assert expired(f, WorldDate(1, 1, 1)) == []
