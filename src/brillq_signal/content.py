"""Recorded messages, tool definitions and documents, checked against the JSON schemas of the conventions."""

from __future__ import annotations

import json
import re
from typing import Any

from .spans import CUT

_KINDS: dict[str, tuple[type, ...]] = {"object": (dict,), "array": (list, tuple), "string": (str,), "number": (int, float), "null": (type(None),)}


def _kind(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    return next((name for name, types in _KINDS.items() if isinstance(value, types)), type(value).__name__)


def _resolve(schema: dict[str, Any], root: dict[str, Any]) -> dict[str, Any]:
    """The schema itself, or the one it points to. The only pointer that leads outside is the one for the
    parameters of a tool, which may be any JSON Schema and so any object."""
    target = schema.get("$ref", "")
    if target.startswith("#/$defs/"):
        found: dict[str, Any] = root["$defs"][target.removeprefix("#/$defs/")]
        return found
    return {"type": "object"} if target else schema


def _break(value: Any, schema: dict[str, Any], root: dict[str, Any], place: str) -> tuple[str, str] | None:
    """The first place where the value does not follow the schema and what to write there, or None. Only places and the
    names of properties are told, never what was recorded."""
    schema = _resolve(schema, root)
    if "anyOf" in schema:
        options = [_resolve(option, root) for option in schema["anyOf"]]
        reasons = [_break(value, option, root, place) for option in options]
        if None in reasons:
            return None
        kinds = list(dict.fromkeys(option["type"] for option in options))
        if _kind(value) not in kinds:
            return _other(value, " or ".join(kinds), place)
        # The parts of a message differ in their type, so the reason that counts is the one of the named type.
        named = value.get("type") if isinstance(value, dict) else None
        same = [option["properties"]["type"].get("const") == named and named is not None for option in options if "properties" in option]
        return reasons[same.index(True)] if True in same else reasons[-1]
    kind = schema.get("type")
    if kind is not None and _kind(value) != kind:
        return _other(value, kind, place)
    if "const" in schema and value != schema["const"]:
        return f"{place} should be {schema['const']!r}", f'write "{schema["const"]}" there'
    if "enum" in schema and value not in schema["enum"]:
        return f"{place} is none of {', '.join(schema['enum'])}", "write the one of them that fits"
    if "not" in schema and _break(value, schema["not"], root, place) is None:
        return f"{place} is {value!r}, which has a form of its own", "give it the fields of that form"
    if kind == "object":
        for name in schema.get("required", ()):
            if name not in value:
                return f"{place}.{name} is missing".lstrip("."), f'add "{name}"' + (f" to {place}" if place else "")
        for name, part in schema.get("properties", {}).items():
            if name in value:
                reason = _break(value[name], part, root, f"{place}.{name}".lstrip("."))
                if reason is not None:
                    return reason
    if kind == "array":
        for number, item in enumerate(value):
            reason = _break(item, schema["items"], root, f"{place}[{number}]")
            if reason is not None:
                return reason
    return None


def _other(value: Any, kind: str, place: str) -> tuple[str, str]:
    return f"{place or 'the value'} should be {kind}, found {_kind(value)}", f"write {place} as {kind}" if place else ""


def _refuse(word: str) -> None:
    raise ValueError(word)


def problem(value: Any, schema: dict[str, Any]) -> tuple[str, str] | None:
    """Why the recorded value does not follow its schema, and what to do about it where one place of it is at fault, or
    None. Text is read as JSON first, because many instrumentations record a structure in that way. NaN, Infinity and
    half of a surrogate pair pass in Python, but other readers of JSON stop there."""
    if isinstance(value, str):
        text = value
        try:
            value = json.loads(text, parse_constant=_refuse)
            if re.search(r"\\u[dD][89a-fA-F]", text):
                json.dumps(value, ensure_ascii=False).encode()
        except UnicodeEncodeError:
            return "the text has half of a surrogate pair, which is no character", CUT
        except (ValueError, RecursionError):
            return "the text is not JSON", ""
    return _break(value, schema, schema, "")
