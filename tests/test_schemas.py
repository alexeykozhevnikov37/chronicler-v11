import copy

from src.schemas import api_schema


def test_strips_numeric_and_array_constraints():
    assert api_schema({"type": "integer", "minimum": 0}) == {"type": "integer"}
    assert api_schema({"type": "array", "items": {"type": "string"}, "minItems": 2, "maxItems": 2}) == \
        {"type": "array", "items": {"type": "string"}}
    assert api_schema({"type": "array", "items": {"type": "string"}, "minItems": 1})["minItems"] == 1


def test_keeps_a_property_named_minimum():
    schema = {"type": "object", "properties": {"minimum": {"type": "integer", "minimum": 1}}}
    assert api_schema(schema) == {"type": "object", "properties": {"minimum": {"type": "integer"}}}


def test_does_not_mutate_its_argument():
    schema = {"type": "object", "properties": {"a": {"type": "array", "items": {"type": "integer", "minimum": 0},
                                                      "minItems": 3, "maxItems": 3}}}
    before = copy.deepcopy(schema)
    api_schema(schema)
    assert schema == before
