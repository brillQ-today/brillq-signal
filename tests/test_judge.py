"""The reader of OTLP JSON against the official parser: google.protobuf.json_format with the classes of opentelemetry-proto.

Both get the same few thousand values for every field, and they have to agree on which ones are right and on what they
say. The Python parser takes some values that the format does not allow. ``too_kind`` names them, each with the rule."""

from __future__ import annotations

import base64
import json
import math
import random
import re
from collections.abc import Callable
from datetime import date
from decimal import Decimal
from enum import Enum
from http import HTTPStatus
from typing import Any

import pytest

from brillq_signal import Span, spans_from_otlp

json_format = pytest.importorskip("google.protobuf.json_format")
trace_pb2 = pytest.importorskip("opentelemetry.proto.trace.v1.trace_pb2")

TRACE, SPAN = "0af7651916cd43dd8448eb211c80319c", "b7ad6b7169203331"
NUMBER = re.compile(r"[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?", re.ASCII)
KINDS = ["unspecified", "internal", "server", "client", "producer", "consumer"]


def too_kind(field: str, raw: Any) -> bool:
    """Whether the Python parser takes this value although the format does not allow it."""
    text = isinstance(raw, str)
    if field == "bytes":  # ProtoJSON: base64 of either alphabet. The parser drops all other characters.
        return text and not re.fullmatch("[A-Za-z0-9+/_-]*={0,2}", raw)
    if field == "enum":  # OTLP: "Values of enum fields MUST be encoded as integer values", and trace.proto defines 0 to 5
        return not isinstance(raw, (int, float)) or isinstance(raw, bool) or raw not in range(6)
    if field in ("double", "whole"):  # conformance tests: no spaces, no underscores, no digits of other scripts,
        loose = text and not NUMBER.fullmatch(raw) and raw not in ("NaN", "Infinity", "-Infinity")
        # and for a double neither true or false nor a number that is too large for it
        return loose or (field == "double" and (isinstance(raw, bool) or (text and bool(NUMBER.fullmatch(raw)) and math.isinf(float(raw)))))
    return False


def request(**fields: Any) -> dict[str, Any]:
    span = {"traceId": TRACE, "spanId": SPAN, "name": "chat", "kind": 3, "startTimeUnixNano": "1767225600000000000", "endTimeUnixNano": "1767225601000000000"}
    return {"resourceSpans": [{"scopeSpans": [{"spans": [{**span, **fields}]}]}]}


def official(data: dict[str, Any]) -> Any:
    """The span as the official parser reads it, or None when it refuses the request."""
    text = json.dumps(data)
    for digits in (TRACE, SPAN):  # OTLP wants hexadecimal ids, and a parser that only knows protobuf wants base64
        text = text.replace(digits, base64.b64encode(bytes.fromhex(digits)).decode())
    try:
        return json_format.Parse(text, trace_pb2.TracesData()).resource_spans[0].scope_spans[0].spans[0]
    except json_format.ParseError:
        return None


def values(seed: str) -> list[Any]:
    """The limits of the types, numbers in all forms that JSON knows and in some that it does not, and no numbers at all."""
    chance = random.Random(seed)
    edges = [edge + step for edge in (0, 2**31, 2**32, 2**53, 2**63, 2**64) for step in (-1, 0, 1)]
    numbers: list[Any] = [*edges, *(-edge for edge in edges), 17.0, 17.7, 1e3, 1.5e1, -0.0, 1e18, 1e19, 1e-400, 1e308, 0.1, *range(-2, 12)]
    for _ in range(900):
        size = 10 ** chance.randint(0, 22)
        numbers.append(chance.choice([chance.randint(-size, size), float(chance.randint(-size, size)), chance.uniform(-size, size)]))
    forms: list[Callable[[Any], Any]] = [
        lambda number: number, str, "{:+}".format, "{:e}".format, "{:E}".format, "{:.1f}".format, "0{}".format, "{}.".format, "{}e2".format, "{} ".format, " {}".format, "{}x".format]
    others: list[Any] = [
        True, False, None, "", " ", "true", "false", "True", "null", "abc", "3x3", "12 34", "12,34", "1_000", "0x11", "١٢٣", "１２３", "1e400", "-1e400", "1e-400",
        "+", "-", ".", "e5", "1e", "--1", "NaN", "Infinity", "-Infinity", "nan", "inf", "-inf", "+Infinity", "INF", " NaN", "-NaN", math.nan, math.inf, -math.inf,
        [], [1], ["a"], {}, {"a": 1}, {"values": []}, "AQI=", "AQI", "-_", "+/", "A", "AAAAA", "A=", "A===", "@@@", "AQ I=", "AQI=\n", "\ud800", "谷歌", "a\u0000b",
        "SPAN_KIND_CLIENT", "STATUS_CODE_ERROR", "CLIENT"]
    return [*others, *(chance.choice(forms)(number) for number in numbers for _ in range(2))]


def compare(field: str, fields: Callable[[Any], dict[str, Any]], mine: Callable[[Span], Any], theirs: Callable[[Any], Any]) -> None:
    """Both readers get a span with each of the values in the field."""
    taken = refused = 0
    for raw in values(field):
        data = request(**fields(raw))
        [span], judge = spans_from_otlp(data), official(data)
        if span.broken:
            assert judge is None or too_kind(field, raw), (raw, span.broken)
            refused += 1
        else:
            assert judge is not None, raw
            ours, other = mine(span), theirs(judge)
            assert type(ours) is type(other) and (ours == other or (math.isnan(ours) and math.isnan(other))), (raw, ours, other)
            taken += 1
    assert taken > 2 and refused > 100


def plain(value: Any) -> Any:
    """A value of the official classes as the Python value that Signal gives."""
    kind = value.WhichOneof("value")
    if kind == "array_value":
        return [plain(item) for item in value.array_value.values]
    if kind == "kvlist_value":
        return {pair.key: plain(pair.value) for pair in value.kvlist_value.values}
    return None if kind is None else getattr(value, kind)


@pytest.mark.parametrize("place", ["attribute", "list", "map", "event", "link"])
@pytest.mark.parametrize(("field", "member"), [("text", "stringValue"), ("boolean", "boolValue"), ("whole", "intValue"), ("double", "doubleValue"), ("bytes", "bytesValue")])
def test_values_of_attributes(field: str, member: str, place: str) -> None:
    def fields(raw: Any) -> dict[str, Any]:
        value: Any = {member: raw}
        if place == "list":
            value = {"arrayValue": {"values": [{"stringValue": "a"}, value]}}
        if place == "map":
            value = {"kvlistValue": {"values": [{"key": "k", "value": value}]}}
        attributes = [{"key": "k", "value": value}]
        if place in ("event", "link"):
            return {f"{place}s": [{"name": "message", "attributes": attributes} if place == "event" else {"traceId": TRACE, "spanId": SPAN, "attributes": attributes}]}
        return {"attributes": attributes}

    def mine(span: Span) -> Any:
        if place in ("event", "link"):  # Signal checks these and does not keep them
            return None
        value = span.attributes["k"]
        value = value[1] if place == "list" else value["k"] if place == "map" else value
        # Bytes stay text, so that a report can hold them.
        return base64.urlsafe_b64decode(value.replace("+", "-").replace("/", "_") + "===") if field == "bytes" and value is not None else value

    def theirs(span: Any) -> Any:
        if place in ("event", "link"):
            return None
        value = plain(span.attributes[0].value)
        return value[1] if place == "list" else value["k"] if place == "map" else value

    compare(field, fields, mine, theirs)


def test_kind_and_status() -> None:
    compare("enum", lambda raw: {"kind": raw}, lambda span: span.kind, lambda span: KINDS[span.kind])
    compare("enum", lambda raw: {"status": {"code": 1 if raw in (3, 4, 5) else raw}}, lambda span: (span.ok, span.error), lambda span: (span.status.code == 1, span.status.code == 2))


@pytest.mark.parametrize("name", ["startTimeUnixNano", "endTimeUnixNano"])
def test_times(name: str) -> None:
    """A time of 0 is none, and Signal has more to say about times: the end is not before the start, and a span of 1970
    was written in another unit. The other time is set so that only the format is at stake."""
    other = {"endTimeUnixNano": 2**64 - 1} if name == "startTimeUnixNano" else {"startTimeUnixNano": 1}
    attribute = "start" if name == "startTimeUnixNano" else "end"
    official_name = f"{attribute}_time_unix_nano"
    for raw in values(name):
        data = request(**{**other, name: raw})
        [span], judge = spans_from_otlp(data), official(data)
        broken = [finding for finding in span.broken if finding.attribute == name and "missing" not in finding.message and "1970 began" not in finding.message]
        assert bool(broken) == (judge is None or too_kind("whole", raw)), (raw, span.broken)
        if not broken:
            assert getattr(span, attribute) == getattr(judge, official_name), raw


@pytest.mark.parametrize("name", ["flags", "droppedAttributesCount", "droppedEventsCount", "droppedLinksCount"])
def test_counts(name: str) -> None:
    compare("whole", lambda raw: {name: raw}, lambda span: None, lambda span: None)


def test_counts_and_times_of_events_and_links() -> None:
    compare("whole", lambda raw: {"events": [{"name": "message", "timeUnixNano": raw}]}, lambda span: None, lambda span: None)
    compare("whole", lambda raw: {"events": [{"name": "message", "droppedAttributesCount": raw}]}, lambda span: None, lambda span: None)
    compare("whole", lambda raw: {"links": [{"traceId": TRACE, "spanId": SPAN, "flags": raw}]}, lambda span: None, lambda span: None)
    compare("whole", lambda raw: {"links": [{"traceId": TRACE, "spanId": SPAN, "droppedAttributesCount": raw}]}, lambda span: None, lambda span: None)


def test_texts() -> None:
    compare("text", lambda raw: {"name": raw or "chat"}, lambda span: span.name, lambda span: span.name)
    compare("text", lambda raw: {"traceState": raw}, lambda span: None, lambda span: None)
    compare("text", lambda raw: {"status": {"message": raw}}, lambda span: None, lambda span: None)
    compare("text", lambda raw: {"events": [{"name": raw or "message"}]}, lambda span: None, lambda span: None)
    compare("text", lambda raw: {"attributes": [{"key": raw or "k", "value": {"boolValue": True}}]}, lambda span: next(iter(span.attributes)), lambda span: span.attributes[0].key)


@pytest.mark.parametrize("fields", [
    *({name: raw} for name in ("attributes", "events", "links", "status") for raw in (5, "x", True, {}, None, {"code": 1}, [{}], [None], [5])),
    *({name: []} for name in ("attributes", "events", "links")),
    *({"attributes": [{"key": "k", "value": raw}]} for raw in (
        {}, None, 5, "x", [1], {"intValue": None}, {"intValue": 1, "stringValue": None}, {"intValue": 1, "stringValue": "x"}, {"intValue": 1, "boolValue": False},
        {"arrayValue": {}}, {"arrayValue": {"values": None}}, {"arrayValue": ["x"]}, {"arrayValue": {"values": {}}}, {"arrayValue": {"values": "x"}}, {"arrayValue": {"values": [None]}},
        {"arrayValue": {"values": [5]}}, {"arrayValue": {"values": [{}]}}, {"kvlistValue": {}}, {"kvlistValue": {"values": {}}}, {"kvlistValue": {"values": [{"key": "a"}]}},
        {"kvlistValue": {"values": [None]}}))])
def test_objects_and_lists(fields: dict[str, Any]) -> None:
    """A list where an object belongs, two kinds of value at once, null inside of a list, and what may be left out."""
    data = request(**fields)
    [span], judge = spans_from_otlp(data), official(data)
    broken = [finding for finding in span.broken if not re.search("no (name|key)", finding.message)]  # OTLP wants names, protobuf does not care
    assert bool(broken) == (judge is None), span.broken
    if not span.broken:
        assert span.attributes == {pair.key: plain(pair.value) for pair in judge.attributes}


@pytest.mark.parametrize("fields", [
    {"attributes": [[]]}, {"events": [[]]}, {"links": [[]]}, {"status": []}, {"attributes": [{"key": "k", "value": []}]}, {"attributes": [{"key": "k", "value": {"arrayValue": []}}]}])
def test_an_empty_list_is_no_object(fields: dict[str, Any]) -> None:
    """The Python parser takes an empty list for an empty object. ProtoJSON writes every message as an object, and
    parsers in other languages refuse the list."""
    assert spans_from_otlp(request(**fields))[0].broken


def test_where_otlp_differs_from_plain_protobuf() -> None:
    """OTLP JSON writes ids as hexadecimal text. A parser that only knows protobuf reads those as base64 and gets 24
    bytes, and what a JSON writer of protobuf makes of a right span is wrong in OTLP: ids in base64 and names of enums."""
    data = request()
    read = json_format.Parse(json.dumps(data), trace_pb2.TracesData()).resource_spans[0].scope_spans[0].spans[0]
    assert len(read.trace_id) == 24 and spans_from_otlp(data)[0].broken == []

    message = trace_pb2.TracesData()
    message.resource_spans.add().scope_spans.add().spans.add(
        trace_id=bytes.fromhex(TRACE), span_id=bytes.fromhex(SPAN), name="chat", kind=3, start_time_unix_nano=1767225600000000000, end_time_unix_nano=1767225601000000000)
    [span] = spans_from_otlp(json.loads(json_format.MessageToJson(message)))
    assert {finding.attribute: finding.fix for finding in span.broken} == {
        "traceId": f'write "traceId": "{TRACE}"', "spanId": f'write "spanId": "{SPAN}"', "kind": 'write "kind": 3'}
    assert (span.trace_id, span.span_id, span.kind) == (TRACE, SPAN, "client")


class Name(str, Enum):
    MODEL = "gpt-x"


def test_a_checker_in_the_program_sees_what_the_exporter_writes(caplog: pytest.LogCaptureFixture) -> None:
    """The SDK and its exporter make a value of OTLP from every value of Python, and leave out what cannot become one."""
    encoder = pytest.importorskip("opentelemetry.exporter.otlp.proto.common.trace_encoder")
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from brillq_signal.otel import Checker

    values: list[Any] = [True, 5, HTTPStatus.OK, 0.5, math.inf, "ü", Name.MODEL, Decimal("1.50"), date(2026, 1, 1), None, [], (1, HTTPStatus.OK), ["a", Name.MODEL], [None, "a"], [1, "a"],
                         {}, {"a": 1, 5: {"b": [Name.MODEL]}, Name.MODEL: 1}, [{"a": 1}, {"b": None}], range(3), {1}]
    lost: dict[str, Any] = {"number": 2**63, "text": "\ud83d", "list": [1, 2**63], "map": {"a": {"b": "\ud83d"}}}
    checker, sent, provider = Checker(), InMemorySpanExporter(), TracerProvider()
    provider.add_span_processor(checker)
    provider.add_span_processor(SimpleSpanProcessor(sent))
    with provider.get_tracer("bot").start_as_current_span("chat", attributes={**{str(number): value for number, value in enumerate(values)}, **lost}):
        pass
    [exported] = spans_from_otlp(json.loads(json_format.MessageToJson(encoder.encode_spans(sent.get_finished_spans()))))
    [seen] = checker.spans
    assert {finding.attribute for finding in seen.broken} == set(lost) == seen.attributes.keys() - exported.attributes.keys()
    for key, value in exported.attributes.items():
        assert (repr(seen.attributes[key]), seen.types[key]) == (repr(value), exported.types[key])
