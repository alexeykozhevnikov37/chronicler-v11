import copy
import importlib

from jsonschema import Draft202012Validator

from chronicler import actions, blocks
from chronicler.schemas import UNSUPPORTED, api_schema

MODULES = ("actions", "blocks", "explore", "narrate", "report", "verdict", "genesis", "world")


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


def _walk(node, found):
    if isinstance(node, dict):
        for key, value in node.items():
            if key in ("properties", "$defs", "definitions"):
                for sub in value.values():
                    _walk(sub, found)
            else:
                if key in UNSUPPORTED and not (key == "minItems" and value in (0, 1)):
                    found.append(key)
                _walk(value, found)
    elif isinstance(node, list):
        for item in node:
            _walk(item, found)


def test_every_schema_in_the_code_is_clean():
    names = []
    for mod in MODULES:
        module = importlib.import_module(f"chronicler.{mod}")
        for name, value in vars(module).items():
            if name.endswith("_SCHEMA") and isinstance(value, dict):
                names.append(name)
                found: list[str] = []
                _walk(api_schema(value), found)
                assert not found, (mod, name, found)
    assert "_SPAN_SCHEMA" in names and "_INQUIRY_SCHEMA" in names


def test_local_validation_still_rejects_what_was_stripped():
    assert not Draft202012Validator(actions._SPAN_SCHEMA).is_valid(
        {"years": -1, "months": 0, "days": 0, "reason": "x"})
    assert not Draft202012Validator(blocks._INQUIRY_SCHEMA).is_valid(
        {"brief": "b?", "definitions": ["a", "b", "c"], "does_not_happen": "d"})
