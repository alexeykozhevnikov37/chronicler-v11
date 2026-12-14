"""The schema that goes to the API: only keywords it accepts (spec §12).

The full schema stays with the local check, which validates every final answer against it and sends an
invalid one back for correction, so what is left out of the request is still enforced."""
import copy

UNSUPPORTED = frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf",
                         "minLength", "maxLength", "minItems", "maxItems", "uniqueItems"})
_NAME_MAPS = ("properties", "$defs", "definitions")
_SCHEMA_LISTS = ("anyOf", "allOf")

_STR = {"type": "string"}
_STRS = {"type": "array", "items": _STR}


def _obj(**props: dict) -> dict:
    """A strict object: every property is required and there are no others."""
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def _arr(item: dict) -> dict:
    return {"type": "array", "items": item}


def _clean(node):
    if isinstance(node, list):
        return [_clean(item) for item in node]
    if not isinstance(node, dict):
        return node
    out = {}
    for key, value in node.items():
        if key in _NAME_MAPS and isinstance(value, dict):
            out[key] = {name: _clean(sub) for name, sub in value.items()}
        elif key == "minItems":
            if value in (0, 1):
                out[key] = value
        elif key in UNSUPPORTED:
            continue
        elif key == "items" or key in _SCHEMA_LISTS:
            out[key] = _clean(value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def api_schema(schema: dict) -> dict:
    """A copy of `schema` without the keywords the API rejects; `schema` itself is not changed."""
    return _clean(schema)
