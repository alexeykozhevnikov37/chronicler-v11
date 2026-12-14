import copy
import importlib

from src.schemas import UNSUPPORTED, api_schema

MODULES = ("actions", "explore", "genesis", "step", "world")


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
    names = set()
    for mod in MODULES:
        module = importlib.import_module(f"src.{mod}")
        for name, value in vars(module).items():
            if name.endswith("_SCHEMA") and isinstance(value, dict):
                names.add(name)
                found: list[str] = []
                _walk(api_schema(value), found)
                assert not found, (mod, name, found)
    assert names == {"_SPAN_SCHEMA", "_INTAKE_SCHEMA", "EXPLORE_SCHEMA", "_TURN_SCHEMA", "_WORLD_SCHEMA",
                     "STEP_SCHEMA", "SHEET_SCHEMA"}
