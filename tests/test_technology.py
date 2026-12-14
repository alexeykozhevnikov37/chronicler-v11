import pytest
from chronicler.technology import *
from chronicler.config import Limits

def test_tech():
    es = parse_tech("- {id: iron, name: Iron, status: common, known_by: [karth], since: 50-01-01, requires: [], notes: ''}\n"
                    "- {id: steel, name: Steel, status: bogus, known_by: [], since: x, requires: [iron], notes: '', absorbs: [bloomery]}\n")
    assert es[0].absorbs == [] and resolve(es, "bloomery").id == "steel" and resolve(es, "nope") is None
    msgs = " ".join(validate_tech(es, Limits()))
    assert "status" in msgs and "since" in msgs

def test_tech_bad_shape():
    with pytest.raises(ValueError):
        parse_tech("a: 1\n")
    with pytest.raises(ValueError):
        parse_tech("- {name: x}\n")
    with pytest.raises(ValueError):
        parse_tech("- just text\n")
    assert parse_tech("") == []

def test_tech_dupes_and_cap():
    es = parse_tech("- {id: a, name: A, status: lost, since: 1-01-01}\n- {id: a, name: A, status: lost, since: 1-01-01}\n")
    assert any("duplicate" in m for m in validate_tech(es, Limits()))
    many = [TechEntry(f"t{i}", "n", "common", [], "1-01-01", [], "", []) for i in range(21)]
    assert any("20" in m for m in validate_tech(many, Limits()))

def test_tech_scalar_lists_rejected():
    for k in ("known_by", "requires", "absorbs"):
        with pytest.raises(ValueError):
            parse_tech("- {id: a, name: A, status: common, since: 1-01-01, %s: karth}\n" % k)
