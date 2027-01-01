"""OTLP JSON by the letter of the format. The rules stand in three places:

- trace.proto, common.proto and resource.proto of opentelemetry-proto 1.12: the fields, their types and what they may hold;
- "JSON Protobuf Encoding" in the OTLP specification: ids are hexadecimal text, enums are numbers, names are written in
  lowerCamelCase, and a receiver ignores the fields that it does not know;
- ProtoJSON (protobuf.dev/programming-guides/json) and the conformance tests of protobuf: how numbers may be written, how
  large they may be, and that null means not set.

A value that breaks a rule is read as far as its meaning is clear, and it becomes a finding of its span. Nothing is
converted in silence.
"""

from __future__ import annotations

import base64
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Iterator
from typing import Any

from .spans import CUT, HALF, INT64, Finding, Span, list_type

KINDS = {0: "unspecified", 1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}
STATUS = {0: "unset", 1: "ok", 2: "error"}
FIXED64, UINT32 = (0, 2**64 - 1), (0, 2**32 - 1)
# A number may stand in quotes, and a whole one may be written as 17.0 or 1e3. Spaces, underscores and the digits of
# other scripts are refused by the conformance tests of protobuf, although int() of Python takes them.
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", re.ASCII)
BASE64 = re.compile(r"[A-Za-z0-9+/_-]*={0,2}")
VALUES = {"stringValue": "string", "boolValue": "boolean", "intValue": "int", "doubleValue": "double", "arrayValue": "array",
          "kvlistValue": "map", "bytesValue": "bytes"}
WANTED = {"string": "Unicode text", "boolean": "true or false", "int": "a whole number that fits into 64 bits", "double": "a number",
          "bytes": "text in base64", "array": 'an object with the list "values"', "map": 'an object with the list "values"'}
FORMS = {"string": '"stringValue": "..."', "boolean": '"boolValue": true', "int": '"intValue": "17"', "double": '"doubleValue": 0.5',
         "bytes": '"bytesValue": "AAEC"', "array": '"arrayValue": {"values": [{"stringValue": "..."}]}',
         "map": '"kvlistValue": {"values": [{"key": "...", "value": {"stringValue": "..."}}]}'}
PARTS = {"resource": '{"attributes": [...]}', "scope": '{"name": "..."}', "status": '{"code": 2} or {}',
         "attributes": '[{"key": "...", "value": {"stringValue": "..."}}]'}
OLDER = {name: [re.sub("[A-Z]", lambda letter: "_" + letter[0].lower(), name)] for name in (
    "resourceSpans", "scopeSpans", "schemaUrl", "droppedAttributesCount", "droppedEventsCount", "droppedLinksCount", "traceId", "spanId",
    "parentSpanId", "traceState", "startTimeUnixNano", "endTimeUnixNano", "timeUnixNano", *VALUES)}  # the names of the .proto files
OLDER["scopeSpans"].append("instrumentationLibrarySpans")  # and those from before version 1.0
OLDER["scope"] = ["instrumentationLibrary"]
MEMBERS = {name: camel for camel in VALUES for name in (camel, *OLDER[camel])}
KEEP = "keep the one that is right"  # nobody but the writer knows which
EXAMPLE_ID, EXAMPLE_TIME = "0af7651916cd43dd8448eb211c80319c", "1767225600000000000"
# A span in 1970 that would be one of this century in another unit.
CENTURY, DAY = (946_684_800, 4_102_444_800), 86_400
UNITS = {1: "seconds", 10**3: "milliseconds", 10**6: "microseconds"}


class _Repeated(dict[str, Any]):
    """An object of a JSON text with names that stand in it more than once. Python keeps the last value of each."""

    names: set[str]


def json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """For ``object_pairs_hook`` of the json module: names that stand in one object twice are not lost in silence."""
    found = dict(pairs)
    if len(found) == len(pairs):
        return found
    repeated = _Repeated(found)
    repeated.names = {name for name, count in Counter(name for name, _ in pairs).items() if count > 1}
    return repeated


def whole(raw: Any, limits: tuple[int, int] = INT64) -> int | None:
    """The whole number that a field with these limits takes out of a JSON value, or None when it takes none."""
    if isinstance(raw, str):
        if len(raw) > 400 or not NUMBER.fullmatch(raw):
            return None
        raw = float(raw) if re.search("[.eE]", raw) else int(raw)
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    return raw if type(raw) is int and limits[0] <= raw <= limits[1] else None


def double(raw: Any) -> float | None:
    """The number that a field of the type double takes out of a JSON value, or None. NaN and Infinity have to stand in
    quotes, and a number that is too large does not become infinite."""
    if raw in ("NaN", "Infinity", "-Infinity"):
        return float(raw)
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)) or (isinstance(raw, str) and not NUMBER.fullmatch(raw)):
        return None
    try:
        number = float(raw)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _boolean(raw: Any) -> bool | None:
    return raw if isinstance(raw, bool) else None


def _text(raw: Any) -> str | None:
    """The text, or None for anything else and for a text with half of a surrogate pair, which is no character."""
    return raw if isinstance(raw, str) and not HALF.search(raw) else None


def _base64(raw: Any) -> str | None:
    """Text in base64, of either alphabet, with or without the signs at its end."""
    return raw if isinstance(raw, str) and BASE64.fullmatch(raw) and len(raw.rstrip("=")) % 4 != 1 else None


def _several(raw: Any) -> list[Any] | None:
    """What a list or a map holds: an object with the list "values", which may be left out."""
    inner = raw.get("values") if isinstance(raw, dict) else ""
    return [] if inner is None else inner if isinstance(inner, list) else None


READ: dict[str, Callable[[Any], Any]] = {"string": _text, "boolean": _boolean, "int": whole, "double": double, "bytes": _base64,
                                         "array": _several, "map": _several}


def written(raw: Any) -> str:
    """How OTLP JSON writes a plain value. A number, true or false in quotes counts as what it says. Other text is not told."""
    if isinstance(raw, bool) or (isinstance(raw, str) and raw.lower() in ("true", "false")):
        return f'"boolValue": {str(raw).lower()}'
    if whole(raw) is not None:
        return f'"intValue": "{whole(raw)}"'
    number = double(json.dumps(raw) if isinstance(raw, (int, float)) else raw)
    if number is not None:  # NaN and Infinity stand in quotes
        return f'"doubleValue": {json.dumps(number if math.isfinite(number) else json.dumps(number))}'
    return FORMS["array" if isinstance(raw, (list, tuple)) else "map" if isinstance(raw, dict) else "string"]


def shown(raw: Any, tell: bool = False) -> str:
    """What stands there, for a message. A text is only told when it is a number or the like in quotes, or when its
    field holds nothing that somebody said."""
    if isinstance(raw, (dict, list)):
        return "an object" if isinstance(raw, dict) else "a list"
    if isinstance(raw, str) and _text(raw) is None:
        return "a text with half of a surrogate pair"
    if isinstance(raw, str) and not (tell or NUMBER.fullmatch(raw) or raw.lower() in ("", "true", "false", "nan", "infinity", "-infinity")):
        return "a text"
    text = json.dumps(raw)
    return text if len(text) <= 42 else text[:38] + "..."


class _Reader:
    """Takes the fields of one span, or of what stands around the spans, and notes what breaks the format. ``place``
    says in front of a field where its object stands."""

    def __init__(self, span: str = "", span_id: str = "") -> None:
        self.span, self.span_id = span, span_id
        self.broken: list[Finding] = []
        self.older: dict[str, str] = {}

    def wrong(self, about: str, message: str, fix: str = "", level: str = "error") -> None:
        self.broken.append(Finding(level, "wrong-format", message, self.span, self.span_id, about, fix))

    def take(self, item: dict[str, Any], name: str) -> Any:
        """The value of a field, or None when it is not set, which null says as well."""
        raw = item.get(name)
        for older in OLDER.get(name, ()):
            if item.get(older) is not None:
                self.older[older] = name
                raw = item[older] if raw is None else raw
        if isinstance(item, _Repeated) and name in item.names:
            self.wrong(name, f"{name} stands in one object more than once, and receivers refuse that or take the last", KEEP)
        return raw

    def part(self, item: dict[str, Any], name: str, place: str = "") -> dict[str, Any]:
        """The object in a field, an empty one when it is not set."""
        raw = self.take(item, name)
        if raw is None or isinstance(raw, dict):
            return raw or {}
        self.wrong(place + name, f"{place}{name} is {shown(raw)}, and OTLP wants an object", f'write "{name}": {PARTS[name]}')
        return {}

    def parts(self, item: dict[str, Any], name: str, place: str = "") -> Iterator[tuple[str, dict[str, Any]]]:
        """The objects in a list, each with its place."""
        raw = self.take(item, name)
        if raw is not None and not isinstance(raw, list):
            self.wrong(place + name, f"{place}{name} is {shown(raw)}, and OTLP wants a list", f'write "{name}": {PARTS.get(name, "[...]")}')
            return
        for number, entry in enumerate(raw or ()):
            where = f"{place}{name}[{number}]"
            if isinstance(entry, dict):
                yield where, entry
            else:
                self.wrong(where, f"{where} is {shown(entry)}, and OTLP wants an object", "write an object, or leave the entry out")

    def text(self, item: dict[str, Any], name: str, place: str = "") -> str:
        raw = self.take(item, name)
        if raw is not None and _text(raw) is None:
            self.wrong(place + name, f"{place}{name} is {shown(raw)}, and OTLP wants {WANTED['string']}", f'write "{name}": "..."')
        return raw if isinstance(raw, str) else ""

    def count(self, item: dict[str, Any], name: str, place: str = "") -> int:
        raw = self.take(item, name)
        found = 0 if raw is None else whole(raw, UINT32)
        if found is None:
            self.wrong(place + name, f"{place}{name} is {shown(raw, True)}, and OTLP wants a whole number from 0 to {UINT32[1]}", f'write it like "{name}": 1')
        return found or 0

    def time(self, item: dict[str, Any], name: str, place: str = "") -> int:
        """Nanoseconds since 1970, or 0. An event may be without a time, a span may not."""
        raw = self.take(item, name)
        found = 0 if raw is None else whole(raw, FIXED64)
        fix = f'write the nanoseconds since 1970, such as "{name}": "{EXAMPLE_TIME}"'
        if found is None:
            self.wrong(place + name, f"{place}{name} is {shown(raw, True)}, and OTLP wants a whole number of nanoseconds since 1970", fix)
        elif not found and not place:
            self.wrong(name, f"{name} is missing, and every span needs one", fix)
        return found or 0

    def choice(self, item: dict[str, Any], name: str, known: dict[int, str], prefix: str, place: str = "") -> str:
        """The meaning of an enum. OTLP forbids the names and a number in quotes, but it is clear what they say."""
        raw = self.take(item, name)
        number = 0 if raw is None else None if isinstance(raw, str) else whole(raw)
        if number in known:
            return known[number]
        word = raw.lower().removeprefix(prefix) if isinstance(raw, str) else None
        meant = next((number for number, meaning in known.items() if word in (meaning, str(number))), None)
        self.wrong(place or name, f"{f'{place}.' if place else ''}{name} is {shown(raw, True)}, and OTLP wants one of the numbers 0 to {max(known)}",
                   f'write "{name}": {meant}' if meant is not None else "write " + ", ".join(f"{number} for {meaning}" for number, meaning in known.items()))
        return known[meant or 0]

    def id(self, item: dict[str, Any], name: str, digits: int, place: str = "") -> str:
        """The id of a trace or a span. The two of the span itself have to be there, and a link may be without."""
        raw = self.take(item, name)
        fix = f'write {digits // 2} bytes as {digits} hexadecimal digits, such as "{name}": "{EXAMPLE_ID[:digits]}"'
        if raw in (None, ""):
            if not place and name != "parentSpanId":
                self.wrong(name, f"{name} is missing, and every span needs one", fix)
            return ""
        if not isinstance(raw, str):
            self.wrong(place + name, f"{place}{name} is {shown(raw)}, and OTLP wants {digits} hexadecimal digits", fix)
            return ""
        meant = re.sub("^0x|-", "", raw)
        if len(meant) != digits and _base64(raw):  # what the JSON writers of protobuf make of bytes when nothing tells them about OTLP
            meant = base64.urlsafe_b64decode(raw.replace("+", "-").replace("/", "_").rstrip("=") + "==").hex()
        right = len(meant) == digits and re.fullmatch("[0-9a-fA-F]+", meant)
        if not right or meant != raw:
            self.wrong(place + name, f"{place}{name} is {shown(raw, True)}, and OTLP wants {digits} hexadecimal digits", f'write "{name}": "{meant}"' if right else fix)
        elif not place and not raw.strip("0"):
            if name == "parentSpanId":  # receivers take zeros for no parent, but the field has to be empty then
                self.wrong(name, "parentSpanId is all zeros, and a span without a parent leaves it empty", 'write "parentSpanId": ""', "warning")
                return ""
            self.wrong(name, f"{name} is all zeros, which stands for no id", fix)
        return meant if right else raw

    def attributes(self, item: dict[str, Any], place: str = "", about: str = "") -> tuple[dict[str, Any], dict[str, str]]:
        """Attributes with their types. ``about`` names the attribute when these are the pairs of a map in its value."""
        values: dict[str, Any] = {}
        types: dict[str, str] = {}
        for where, entry in self.parts(item, "values" if about else "attributes", place):
            raw = self.take(entry, "key")
            key = _text(raw)
            if not key:
                said = "has no key" if raw in (None, "") else f"has {shown(raw)} as its key"
                self.wrong(about or where, f"{where} {said}, and every attribute has a name", "give it a name, or leave it out")
                continue
            if key in values:
                self.wrong(about or place + key, f"{place}{key} is there more than once, and receivers may take any of the values", KEEP)
            values[key], types[key] = self.value(self.take(entry, "value"), place + key, about or place + key)
        return values, types

    def value(self, raw: Any, place: str, about: str) -> tuple[Any, str]:
        """A value with its type. One that breaks the format stays as it is written and has the type "invalid"."""
        if raw is None:
            return None, "empty"
        if not isinstance(raw, dict):
            self.wrong(about, f"{place} is {shown(raw)}, and OTLP wants an object that names the kind of the value", f'write "value": {{{written(raw)}}}')
            return raw, "invalid"
        names = [name for name, content in raw.items() if content is not None]
        kinds = list(dict.fromkeys(MEMBERS[name] for name in names if name in MEMBERS))
        self.older |= {name: MEMBERS[name] for name in names if MEMBERS.get(name, name) != name}
        if not names:
            return None, "empty"
        content = raw[next((name for name in names if name in MEMBERS), names[0])]
        if not kinds:  # a receiver passes over a field that it does not know, and the value is lost
            self.wrong(about, f"{place} has {shown(names[0], True)}, which is no kind of value, so a receiver finds none", f"write {written(content)}", "warning")
            return content, "invalid"
        if len(kinds) > 1 or (isinstance(raw, _Repeated) and kinds[0] in raw.names):
            self.wrong(about, f"{place} has {' and '.join(kinds) if kinds[1:] else f'{kinds[0]} twice'}, and a value has one kind and one content", KEEP)
            return content, "invalid"
        kind = VALUES[kinds[0]]
        value = READ[kind](content)
        if value is None:
            instead = written(content)
            self.wrong(about, f'{place} has "{kinds[0]}": {shown(content)}, which is not {WANTED[kind]}',
                       CUT if kind == "string" and isinstance(content, str) else f"write {instead}" if kinds[0] in instead else
                       f"write {WANTED[kind]}, such as {FORMS[kind]}, or write {instead}")
            return content, "invalid"
        if kind == "map":
            pairs, types = self.attributes(content, f"{place}.", about)
            return pairs, "invalid" if "invalid" in types.values() else "map"
        if kind == "array":
            items = [self.item(item, f"{place}[{number}]", about) for number, item in enumerate(value)]
            return [item for item, _ in items], list_type({kind for _, kind in items})
        return value, kind

    def item(self, raw: Any, place: str, about: str) -> tuple[Any, str]:
        if raw is not None:
            return self.value(raw, place, about)
        self.wrong(about, f"{place} is null, which a list cannot hold", "write {} for an item without a value")
        return None, "invalid"

    def told(self) -> list[Finding]:
        """What was found since the last time, with the names of fields that the format does not allow as one finding."""
        if self.older:
            self.wrong("names of fields", f"OTLP JSON does not know the names {', '.join(self.older)}, and a receiver passes over such fields",
                       f"write {', '.join(dict.fromkeys(self.older.values()))}")
        found, self.broken, self.older = self.broken, [], {}
        return found


def _span(raw: dict[str, Any], resource: dict[str, Any], schema_url: str, around: _Reader) -> Span:
    """One span with what breaks the format in it, and before it since the last span."""
    reader = _Reader(str(raw.get("name") or ""), str(raw.get("spanId") or raw.get("span_id") or ""))
    reader.older, around.older = around.older, {}
    trace_id, span_id, parent_id = reader.id(raw, "traceId", 32), reader.id(raw, "spanId", 16), reader.id(raw, "parentSpanId", 16)
    name, kind = reader.text(raw, "name"), reader.choice(raw, "kind", KINDS, "span_kind_")
    if raw.get("name") in (None, ""):
        reader.wrong("name", "name is missing, and every span needs one", 'write "name": "..." with what the span does, such as "chat gpt-4o"')
    start, end = reader.time(raw, "startTimeUnixNano"), reader.time(raw, "endTimeUnixNano")
    if 0 < end < start:
        reader.wrong("endTimeUnixNano", f"the span ends {start - end} ns before it starts", "take both times from one clock, the start first")
    for factor, unit in UNITS.items():
        if CENTURY[0] * factor <= start < CENTURY[1] * factor and end < start + DAY * factor:
            reader.wrong("startTimeUnixNano", f"the span starts {start} ns after 1970 began; the number looks like {unit}",
                         f'write nanoseconds: "startTimeUnixNano": "{start * 10**9 // factor}", and the other times in the same way', "warning")
    attributes, types = reader.attributes(raw)
    status = reader.part(raw, "status")
    code = reader.choice(status, "code", STATUS, "status_code_", "status")
    reader.text(status, "message", "status.")
    reader.text(raw, "traceState")
    reader.text(raw, "type")
    dropped, *_ = (reader.count(raw, count) for count in ("droppedAttributesCount", "flags", "droppedEventsCount", "droppedLinksCount"))
    for where, event in reader.parts(raw, "events"):
        reader.time(event, "timeUnixNano", f"{where}.")
        if not reader.text(event, "name", f"{where}.") and event.get("name") in (None, ""):
            reader.wrong(f"{where}.name", f"{where} has no name, and every event needs one", 'write "name": "..." with what happened')
        reader.attributes(event, f"{where}.")
        reader.count(event, "droppedAttributesCount", f"{where}.")
    for where, link in reader.parts(raw, "links"):
        reader.id(link, "traceId", 32, f"{where}.")
        reader.id(link, "spanId", 16, f"{where}.")
        reader.text(link, "traceState", f"{where}.")
        reader.attributes(link, f"{where}.")
        reader.count(link, "flags", f"{where}.")
        reader.count(link, "droppedAttributesCount", f"{where}.")
    return Span(name, kind, attributes, types, span_id, parent_id, trace_id, code == "error", resource, code == "ok", start, end, schema_url, dropped,
                [*around.told(), *reader.told()])


def spans_from_otlp(data: dict[str, Any]) -> list[Span]:
    """The spans of one OTLP export request in JSON, each with what breaks the format in it. What is wrong around the
    spans, such as an attribute of their resource, stands with the next span. ValueError says what is wrong when there
    is none."""
    spans: list[Span] = []
    around = _Reader()
    try:
        for place, group in around.parts(data, "resourceSpans"):
            resource = around.part(group, "resource", f"{place}.")
            attributes, _ = around.attributes(resource, "resource.")
            around.count(resource, "droppedAttributesCount", "resource.")
            around.text(group, "schemaUrl", f"{place}.")  # the version of the resource, which says nothing about the spans
            for inner, scoped in around.parts(group, "scopeSpans", f"{place}."):
                scope, schema_url = around.part(scoped, "scope", f"{inner}."), around.text(scoped, "schemaUrl", f"{inner}.")
                around.text(scope, "name", "scope.")
                around.text(scope, "version", "scope.")
                around.attributes(scope, "scope.")
                around.count(scope, "droppedAttributesCount", "scope.")
                spans += [_span(raw, attributes, schema_url, around) for _, raw in around.parts(scoped, "spans", f"{inner}.")]
    except RecursionError:
        raise ValueError("the values of an attribute are nested too deeply") from None
    after = around.told()
    if after and not spans:
        raise ValueError(f"no spans: {after[0].message}")
    if after:
        spans[-1].broken += after
    return spans
