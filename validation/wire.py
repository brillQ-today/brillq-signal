"""The reader of OTLP JSON against the tests that protobuf has for its own parsers.

Every parser for protobuf has to decide the cases of binary_json_conformance_suite.cc: what it takes and what it refuses.
A case gives a value to a field of a test message, such as {"optionalInt64": "1_000"}. Here the field of a span that has
the same type gets the value, and brillQ Signal has to take it or to report a wrong format. The official parser for
Python decides the same spans.

The reader was written with these tests at hand. So the figure says that it keeps to the format, and not how it does on
tests that nobody had seen.
"""

from __future__ import annotations

import base64
import json
import re
import warnings
from collections.abc import Iterator
from typing import Any

from google.protobuf import json_format
from opentelemetry.proto.trace.v1.trace_pb2 import TracesData

from brillq_signal import spans_from_otlp
from brillq_signal.otlp import json_object

COMMIT = "57aab0176bf995aba977546bad7ea427af0853db"  # of protobuf, 31 December 2026
SUITE = f"https://raw.githubusercontent.com/protocolbuffers/protobuf/{COMMIT}/conformance/binary_json_conformance_suite.cc"
# A case in C++: what is expected, then its name, its importance and the JSON text. Those with a free choice are left out.
CASE = re.compile(r"\b(RunValidJsonTest|RunValidJsonTestWithValidator|ExpectParseFailureForJson)\(\s*(?=\")")
LEVEL = re.compile(r",\s*(?:REQUIRED|RECOMMENDED),\s*")
PIECE = re.compile(r'(?:\s|//[^\n]*\n)*(?:R"(\w*)\((.*?)\)\1"|"((?:[^"\\]|\\.)*)")', re.S)
ESCAPED = re.compile(rb"\\(x[0-9A-Fa-f]{2}|.)", re.S)
LETTERS = {b"n": b"\n", b"t": b"\t", b"r": b"\r", b"v": b"\v", b"f": b"\f", b"0": b"\0"}
# The types of the test message, and where a span has them. Maps, times and the other types of protobuf are not in OTLP.
VALUES = {"Int32": "intValue", "Int64": "intValue", "Float": "doubleValue", "Double": "doubleValue", "Bool": "boolValue", "String": "stringValue",
          "Bytes": "bytesValue"}
ONE_OF = {**VALUES, "Uint32": "intValue", "Uint64": "intValue", "NestedMessage": "kvlistValue"}
FIELDS = {"Uint32": "droppedAttributesCount", "Uint64": "startTimeUnixNano", "NestedEnum": "kind"}
# An attribute has room for 64 bits, and in OTLP "the enum name strings MUST NOT be used". So these are decided otherwise.
OTHERWISE = {"Int32FieldTooLarge", "Int32FieldTooSmall", "FloatFieldTooLarge", "FloatFieldTooSmall", "EnumField", "EnumFieldUnknownValue"}
TRACE, SPAN = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"


def _text(source: str, at: int) -> tuple[str, int]:
    """The C++ text that begins here, which may consist of several pieces, and where it ends."""
    text = b""
    while piece := PIECE.match(source, at):
        plain = ESCAPED.sub(lambda found: bytes.fromhex(found[1][1:].decode()) if found[1][:1] == b"x" else LETTERS.get(found[1], found[1]), (piece[3] or "").encode())
        text, at = text + (piece[2].encode() if piece[2] is not None else plain), piece.end()
    return text.decode(), at


def cases(source: str) -> Iterator[tuple[str, str, bool]]:
    """Name, JSON text, and whether the text is right."""
    for call in CASE.finditer(source):
        name, at = _text(source, call.end())
        level = LEVEL.match(source, at)
        if level and name not in OTHERWISE:
            yield name, _text(source, level.end())[0], not call[1].startswith("Expect")


def _list(kind: str, text: str) -> str:
    """OTLP has the items of a list one level deeper, each with the name of its type."""
    try:
        items = json.loads(text)[f"repeated{kind}"]
    except ValueError:  # no JSON, and it stays so
        return text.replace(f"repeated{kind}", "arrayValue")

    def one(item: Any) -> Any:
        return item if item is None else {VALUES[kind]: item} if kind in VALUES else {"intValue": item["a"]} if isinstance(item, dict) else item

    return json.dumps({"arrayValue": {"values": [one(item) for item in items] if isinstance(items, list) else one(items)}})


def in_a_span(text: str) -> str | None:
    """The JSON text of a request whose span has the value of the case, or None when no field of a span has its type."""
    fields = re.findall(r"[\"'](optional|repeated|oneof)(\w+)[\"']", text)
    label, kind = fields[0] if fields else ("", "")
    start = '"startTimeUnixNano": 1, '
    if label == "oneof" and {each for _, each in fields} <= ONE_OF.keys():
        value = re.sub(r"oneof(\w+)", lambda found: ONE_OF[found[1]], text)
    elif len(fields) != 1:
        return None
    elif label == "repeated" and kind in {*VALUES, "NestedMessage"}:
        value = _list(kind, text)
    elif label == "optional" and kind in VALUES:
        value = text.replace(f"optional{kind}", VALUES[kind])
    elif label == "optional" and kind in FIELDS:
        value = ""
        start = ("" if kind == "Uint64" else start) + text.replace(f"optional{kind}", FIELDS[kind]).strip()[1:-1] + ", "
    else:
        return None
    inside = f'"attributes": [{{"key": "k", "value": {value}}}]' if value else '"attributes": []'
    span = f'"traceId": "{TRACE}", "spanId": "{SPAN}", "name": "chat", {start}"endTimeUnixNano": "18446744073709551615", {inside}'
    return f'{{"resourceSpans": [{{"scopeSpans": [{{"spans": [{{{span}}}]}}]}}]}}'


def signal_takes(request: str) -> bool:
    try:
        data: Any = json.loads(request, object_pairs_hook=json_object)
    except ValueError:
        return False
    # A span that began in 1970, or that has no start, is right by the format.
    return all(re.search("1970 began|is missing", finding.message) for span in spans_from_otlp(data) for finding in span.broken)


def official_takes(request: str) -> bool:
    for digits in (TRACE, SPAN):  # OTLP wants hexadecimal ids, and a parser that only knows protobuf wants base64
        request = request.replace(digits, base64.b64encode(bytes.fromhex(digits)).decode())
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", FutureWarning)  # "will not be acceptable ... in a future release"
        try:
            json_format.Parse(request, TracesData())
        except json_format.ParseError:
            return False
    return True


def measure(source: str) -> dict[str, Any]:
    """How many of the cases each of the two decides as the tests want it. Cases that are the same in a span count once."""
    spans = {request: (name, right) for name, text, right in cases(source) if (request := in_a_span(text))}
    wrong = {who: sorted(name for request, (name, right) in spans.items() if takes(request) != right)
             for who, takes in (("brillQ Signal", signal_takes), ("the official parser for Python", official_takes))}
    return {"protobuf": COMMIT, "cases": len(spans), "to take": sum(right for _, right in spans.values()),
            "decided rightly": {who: len(spans) - len(names) for who, names in wrong.items()}, "decided otherwise": wrong}
