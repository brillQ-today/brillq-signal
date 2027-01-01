"""OTLP JSON by the letter: what a field takes, and what becomes a finding with its place instead of another value.
tests/test_judge.py puts the same questions to the parser of protobuf."""

import json
import math
import re
from datetime import date
from decimal import Decimal
from enum import Enum, IntEnum

import pytest
from test_signal import GOOD_CHAT, attr, ident, save, span, trace

from brillq_signal import Span, lint, lint_span, load_spans, make_span, spans_from_otlp
from brillq_signal.cli import main

TOKENS = "gen_ai.usage.input_tokens"


def read(changes=(), **attributes):
    """A good span with changed fields, and with the raw value of attributes."""
    raw = span("chat gpt-x", "1", None, 3, GOOD_CHAT)
    for name, value in attributes.items():
        key = name.replace("__", ".")
        raw["attributes"] = [each for each in raw["attributes"] if each["key"] != key] + [{"key": key, "value": value}]
    return spans_from_otlp(trace([raw | dict(changes)]))


def told(spans):
    """What breaks the format, as (attribute or field, message, repair)."""
    return [(f.attribute, f.message, f.fix) for f in lint(spans).findings if f.code == "wrong-format"]


@pytest.mark.parametrize(("raw", "value"), [
    ('"17"', 17), ("17", 17), ("17.0", 17), ("1e3", 1000), ('"1e3"', 1000), ('"17.0"', 17), ('"-0"', 0), ('"0"', 0),
    ('"9223372036854775807"', 2**63 - 1), ("9007199254740993", 2**53 + 1)])
def test_whole_numbers_as_receivers_take_them(raw, value):
    spans = read(gen_ai__usage__input_tokens={"intValue": json.loads(raw)})
    assert spans[0].attributes[TOKENS] == value and isinstance(spans[0].attributes[TOKENS], int) and told(spans) == []


@pytest.mark.parametrize("raw", ["17.7", '"17.7"', "true", "false", '"true"', '""', '" 17"', '"1_000"', '"\\u0663"', '"0x11"', "[17]", "{}",
                                 "9223372036854775808", '"9223372036854775808"', "-9223372036854775809", '"1e400"', "1e400", '"NaN"', '"seventeen"'])
def test_no_other_value_is_made_of_a_wrong_number(raw):
    """17.7 is not 17, and true is not 1: the value stays as it is written, and no wrong number scores 100."""
    [read_span] = spans = read(gen_ai__usage__input_tokens={"intValue": json.loads(raw)})
    assert repr(read_span.attributes[TOKENS]) == repr(json.loads(raw)) and read_span.types[TOKENS] == "invalid"
    [(attribute, message, fix)] = told(spans)
    assert attribute == TOKENS and message.startswith(f'{TOKENS} has "intValue": ') and "whole number that fits into 64 bits" in message
    assert fix.startswith("record a whole number, in OTLP JSON like")
    report = lint(spans)
    assert report.errors and report.completeness == 100 and (report.wrong, report.values) == (1, len(GOOD_CHAT) + 3)
    assert report.correctness < 100


@pytest.mark.parametrize(("key", "raw", "value", "said"), [
    ("gen_ai.request.stream", {"boolValue": True}, True, None),
    ("gen_ai.request.stream", {"boolValue": 1}, 1, 'has "boolValue": 1, which is not true or false'),
    ("gen_ai.request.stream", {"boolValue": "true"}, "true", 'has "boolValue": "true", which is not true or false'),
    ("gen_ai.request.temperature", {"doubleValue": 1}, 1.0, None),
    ("gen_ai.request.temperature", {"doubleValue": "0.5"}, 0.5, None),
    ("gen_ai.request.temperature", {"doubleValue": True}, True, 'has "doubleValue": true, which is not a number'),
    ("gen_ai.request.temperature", {"doubleValue": "1e400"}, "1e400", 'has "doubleValue": "1e400", which is not a number'),
    ("gen_ai.request.temperature", {"doubleValue": "inf"}, "inf", 'has "doubleValue": a text, which is not a number'),
    ("gen_ai.request.temperature", {"doubleValue": 10**400}, 10**400, f'has "doubleValue": 1{"0" * 37}..., which is not a number'),
    ("gen_ai.response.id", {"stringValue": ""}, "", None),
    ("gen_ai.response.id", {"stringValue": 5}, 5, 'has "stringValue": 5, which is not Unicode text'),
    ("gen_ai.response.id", {"stringValue": "\ud800"}, "\ud800", 'has "stringValue": a text with half of a surrogate pair, which is not Unicode text'),
    ("team", {"bytesValue": "AAE="}, "AAE=", None),
    ("team", {"bytesValue": "AA-_"}, "AA-_", None),
    ("team", {"bytesValue": "A"}, "A", 'has "bytesValue": a text, which is not text in base64'),
    ("team", {"bytesValue": "A!A="}, "A!A=", 'has "bytesValue": a text, which is not text in base64'),
    ("gen_ai.response.finish_reasons", {"arrayValue": ["stop"]}, ["stop"], 'has "arrayValue": a list, which is not an object with the list "values"'),
    ("team", {"arrayValue": {"values": [{"intValue": "1"}, {"intValue": 1.5}]}}, [1, 1.5], '[1] has "intValue": 1.5, which is not a whole number that fits into 64 bits'),
    ("team", {"arrayValue": {"values": [None]}}, [None], "[0] is null, which a list cannot hold"),
    ("team", {"kvlistValue": {"values": [{"key": "a", "value": {"arrayValue": {"values": [{"boolValue": 0}]}}}]}}, {"a": [0]}, '.a[0] has "boolValue": 0, which is not true or false'),
    ("team", {"kvlistValue": {"values": [{"key": "a", "value": {"intValue": 1}}, {"key": "a", "value": {"intValue": 2}}]}}, {"a": 2},
     ".a is there more than once, and receivers may take any of the values"),
    ("team", {"kvlistValue": {"values": [{"value": {"intValue": 1}}]}}, {}, ".values[0] has no key, and every attribute has a name"),
    ("team", {"stringValue": "a", "intValue": 1}, "a", "has stringValue and intValue, and a value has one kind and one content"),
    ("team", {"integerValue": 5}, 5, 'has "integerValue", which is no kind of value, so a receiver finds none'),
    ("team", "a", "a", "is a text, and OTLP wants an object that names the kind of the value"),
    ("team", {"stringValue": None}, None, None), ("team", {}, None, None), ("team", None, None, None)])
def test_the_kinds_of_values(key, raw, value, said):
    spans = read(**{key.replace(".", "__"): raw})
    assert repr(spans[0].attributes[key]) == repr(value)
    messages = [(attribute, message) for attribute, message, _ in told(spans)]
    assert messages == ([(key, key + ("" if said.startswith(("[", ".")) else " ") + said)] if said else [])


def test_a_name_twice_in_one_object_is_seen(tmp_path):
    """Python keeps the last one of two, and a receiver may keep the first."""
    text = json.dumps(trace([span("chat gpt-x", "1", None, 3, GOOD_CHAT)]))
    for once, twice, about in (('{"intValue": "120"}', '{"intValue": "120", "intValue": "17"}', TOKENS), ('"kind": 3', '"kind": 1, "kind": 3', "kind")):
        assert text.count(once) == 1
        [(attribute, message, fix)] = told(load_spans(save(tmp_path, text.replace(once, twice))))
        assert attribute == about and ("more than once" in message or "twice" in message) and fix == "keep the one that is right"


@pytest.mark.parametrize(("field", "raw", "said", "fix"), [
    ("traceId", "abc", 'traceId is "abc", and OTLP wants 32 hexadecimal digits', "write 16 bytes as 32 hexadecimal digits"),
    ("traceId", "0" * 32, "traceId is all zeros, which stands for no id", "write 16 bytes"),
    ("traceId", None, "traceId is missing, and every span needs one", "write 16 bytes"),
    ("traceId", "W47/95gDgQPSabYzgT/GDA==", 'traceId is "W47/95gDgQPSabYzgT/GDA==", and OTLP wants', 'write "traceId": "5b8efff798038103d269b633813fc60c"'),  # base64
    ("traceId", "0x5b8efff798038103d269b633813fc60c", 'traceId is "0x5b8e', 'write "traceId": "5b8efff798038103d269b633813fc60c"'),
    ("spanId", "eee19b7ec3c1b17", 'spanId is "eee19b7ec3c1b17", and OTLP wants 16 hexadecimal digits', "write 8 bytes as 16 hexadecimal digits"),
    ("spanId", 5, "spanId is 5, and OTLP wants 16", "write 8 bytes"),
    ("parentSpanId", "0" * 16, "parentSpanId is all zeros, and a span without a parent leaves it empty", 'write "parentSpanId": ""'),
    ("kind", "SPAN_KIND_CLIENT", 'kind is "SPAN_KIND_CLIENT", and OTLP wants one of the numbers 0 to 5', 'write "kind": 3'),
    ("kind", "3", 'kind is "3", and OTLP wants one of the numbers 0 to 5', 'write "kind": 3'),
    ("kind", 7, "kind is 7, and OTLP wants one of the numbers 0 to 5", 'start the span as client, in OTLP JSON "kind": 3'),
    ("status", {"code": "STATUS_CODE_UNSET"}, 'status.code is "STATUS_CODE_UNSET", and OTLP wants one of the numbers 0 to 2', 'write "code": 0'),
    ("status", {"code": 2.5}, "status.code is 2.5, and OTLP wants one of the numbers 0 to 2", "write 0 for unset, 1 for ok, 2 for error"),
    ("status", {"message": 5}, "status.message is 5, and OTLP wants Unicode text", 'write "message": "..."'),
    ("status", 0, "status is 0, and OTLP wants an object", 'write "status": {"code": 2} or {}'),
    ("startTimeUnixNano", "2026-01-01T00:00:00Z", 'startTimeUnixNano is "2026-01-01T00:00:00Z", and OTLP wants a whole number of nanoseconds', "write the nanoseconds since 1970"),
    ("startTimeUnixNano", 0, "startTimeUnixNano is missing, and every span needs one", "write the nanoseconds since 1970"),
    ("startTimeUnixNano", 2**64, "startTimeUnixNano is 18446744073709551616, and OTLP wants", "write the nanoseconds"),
    ("droppedAttributesCount", -1, "droppedAttributesCount is -1, and OTLP wants a whole number from 0 to 4294967295", 'write it like "droppedAttributesCount": 1'),
    ("flags", 2**32, "flags is 4294967296, and OTLP wants", 'write it like "flags": 1'),
    ("events", [{"name": "e", "timeUnixNano": -1}], "events[0].timeUnixNano is -1, and OTLP wants", "write the nanoseconds since 1970"),
    ("events", [{"timeUnixNano": 5}], "events[0] has no name, and every event needs one", 'write "name": "..." with what happened'),
    ("events", [{"name": "e", "attributes": [attr("a", 1) | {"value": {"intValue": True}}]}], 'events[0].a has "intValue": true, which is not', "write "),
    ("links", [{"traceId": "zz"}], 'links[0].traceId is "zz", and OTLP wants 32', "write 16 bytes"),
    ("links", {}, "links is an object, and OTLP wants a list", 'write "links": [...]'),
    ("attributes", {"a": 1}, "attributes is an object, and OTLP wants a list",
     'write "attributes": [{"key": "...", "value": {"stringValue": "..."}}]')])
def test_the_fields_of_a_span(field, raw, said, fix):
    [(about, message, repair)] = told(read({field: raw}))
    assert about.split(".")[0].split("[")[0] == field and message.startswith(said) and repair.startswith(fix)
    assert lint(read({field: raw})).correctness < 100


@pytest.mark.parametrize("fields", [
    {"parentSpanId": ""}, {"parentSpanId": None}, {"traceId": "5B8EFFF798038103D269B633813FC60C"}, {"kind": 3.0}, {"flags": 257}, {"flags": "1"},
    {"startTimeUnixNano": 1, "endTimeUnixNano": 1}, {"endTimeUnixNano": "1.7672256e18"}, {"status": {}}, {"status": {"code": 0, "message": ""}},
    {"links": [{"attributes": [attr("a", 1)]}]}, {"events": [{"name": "e"}]}, {"traceState": "a=b"}, {"somethingNew": 5}, {"droppedAttributesCount": 0}])
def test_what_the_format_allows(fields):
    assert lint(read(fields)).findings == []


def test_a_span_that_ends_before_it_starts():
    assert told(read({"startTimeUnixNano": "9", "endTimeUnixNano": "5"})) == [
        ("endTimeUnixNano", "the span ends 4 ns before it starts", "take both times from one clock, the start first")]


@pytest.mark.parametrize(("factor", "unit"), [(10**9, "seconds"), (10**6, "milliseconds"), (10**3, "microseconds")])
def test_times_in_another_unit(factor, unit):
    start = 1_767_225_600_000_000_000
    [(field, message, fix)] = told(read({"startTimeUnixNano": str(start // factor), "endTimeUnixNano": str((start + 2 * 10**9) // factor)}))
    assert field == "startTimeUnixNano" and f"looks like {unit}" in message and f'"startTimeUnixNano": "{start}"' in fix
    assert told(read({"startTimeUnixNano": start, "endTimeUnixNano": start + 1})) == []


def test_what_is_wrong_around_the_spans_stands_with_the_next_one():
    data = trace([span("chat gpt-x", "1", None, 3, GOOD_CHAT), span("chat gpt-x", "2", None, 3, GOOD_CHAT)])
    group = data["resourceSpans"][0]
    group["resource"]["attributes"].append({"key": "pid", "value": {"intValue": "7.5"}})
    group["scopeSpans"][0]["scope"] = {"name": 5}
    first, second = spans_from_otlp(data)
    assert [f.attribute for f in first.broken] == ["resource.pid", "scope.name"] and second.broken == []
    data["resourceSpans"].append("lost")
    assert [f.message for f in spans_from_otlp(data)[1].broken] == ["resourceSpans[1] is a text, and OTLP wants an object"]


@pytest.mark.parametrize(("data", "said"), [
    ({"resourceSpans": {}}, "no spans: resourceSpans is an object, and OTLP wants a list"),
    ({"resourceSpans": [5]}, "no spans: resourceSpans[0] is 5, and OTLP wants an object"),
    ({"resourceSpans": [{"scopeSpans": [{"spans": [None]}]}]}, "no spans: resourceSpans[0].scopeSpans[0].spans[0] is null, and OTLP wants an object"),
    ({"resourceSpans": [{"scopeSpans": [{"spans": [{"attributes": [{"key": "a", "value": "NEST"}]}]}]}]}, "nested too deeply")])
def test_a_file_without_a_readable_span_is_an_error_in_one_line(tmp_path, capsys, data, said):
    deep = '{"arrayValue":{"values":[' * 900 + "]}}" * 900
    path = save(tmp_path, json.dumps(data).replace('"NEST"', deep))
    assert main(["check", str(path)]) == 2
    error = capsys.readouterr().err
    assert said in error and str(path) in error and "Traceback" not in error


def test_brackets_without_an_end(tmp_path, capsys):
    """Some builds of Python give up on so many levels, and others read on to the ends that are missing."""
    path = save(tmp_path, "[" * 100_000)
    assert main(["check", str(path)]) == 2
    error = capsys.readouterr().err
    assert ("is nested too deeply" in error or "is not valid JSON" in error) and str(path) in error and "Traceback" not in error


def test_earlier_names_of_fields_are_read_and_reported_once():
    data = trace([span("chat gpt-x", "1", None, 3, GOOD_CHAT)])
    group = data["resourceSpans"][0]
    group["instrumentationLibrarySpans"] = group.pop("scopeSpans")
    raw = group["instrumentationLibrarySpans"][0]["spans"][0]
    raw["trace_id"] = raw.pop("traceId")
    [(about, message, fix)] = told(spans_from_otlp(data))
    assert about == "names of fields" and "instrumentationLibrarySpans, trace_id" in message and fix == "write scopeSpans, traceId"


@pytest.mark.parametrize(("key", "value", "code"), [
    (TOKENS, True, "wrong-type"), (TOKENS, 17.0, "wrong-type"), (TOKENS, "17", "wrong-type"), (TOKENS, 2**63, "wrong-format"),
    ("gen_ai.request.temperature", False, "wrong-type"), ("gen_ai.request.stream", 1, "wrong-type"),
    ("gen_ai.response.finish_reasons", [1, 2**64], "wrong-format"), (TOKENS, 17, None), ("gen_ai.request.temperature", 1, None)])
def test_plain_values_get_the_same_care(key, value, code):
    """A bool of Python is an int to isinstance(), and no number for a receiver."""
    findings, tally = lint_span(make_span("chat gpt-x", {**GOOD_CHAT, key: value}))
    assert [f.code for f in findings] == ([code] if code else []) and tally.values[key] == (code is None)


def test_what_opentelemetry_does_not_know_is_the_text_that_the_sdk_makes_of_it():
    """A number of another package is no number for a receiver, and the rules can read every value."""
    made = make_span("chat gpt-x", {**GOOD_CHAT, TOKENS: Decimal(17), "gen_ai.response.id": date(2026, 1, 1), "server.address": date(2026, 1, 1),
                                    "gen_ai.response.finish_reasons": (Decimal(1),), "team": {1: (bytearray(b"a"), None)}})
    assert made.attributes[TOKENS] == "17" and made.attributes["server.address"] == "2026-01-01" and made.attributes["gen_ai.response.finish_reasons"] == ["1"]
    assert made.attributes["team"] == {"1": [b"a", None]} and made.types["team"] == "map"
    [finding] = lint_span(made)[0]
    assert finding.message == f"{TOKENS} should be int, found string" and finding.fix.startswith("record the whole number 17")


class Model(str, Enum):
    BIG = "gpt-x"


class Port(IntEnum):
    TLS = 443


def test_a_member_of_an_enum_that_is_a_text_or_a_number_is_right():
    """An exporter writes only the text or the number."""
    made = make_span("chat gpt-x", {**GOOD_CHAT, "gen_ai.request.model": Model.BIG, "gen_ai.response.finish_reasons": [Model.BIG], "server.port": Port.TLS})
    assert lint_span(made)[0] == [] and {type(made.attributes[key]) for key in ("gen_ai.request.model", "server.port")} == {str, int}
    assert type(made.attributes["gen_ai.response.finish_reasons"][0]) is str
    [finding] = lint_span(make_span(f"chat {Model.BIG!s}", {**GOOD_CHAT, "gen_ai.request.model": Model.BIG}))[0]
    assert finding.fix.startswith('name it "chat gpt-x"')


@pytest.mark.parametrize(("value", "said", "fix"), [
    ("Hi \ud83d", "a text with half of a surrogate pair, which is no character", "shorten texts between two characters, not inside of one"),
    ({"parts": ["\ud83d\ude00", 2**63]}, "a text with half of a surrogate pair, which is no character", "shorten texts between two characters, not inside of one"),
    ([{"a": 2**63}], "a whole number that does not fit into 64 bits", "record a smaller number, or text"),
    (-2**63 - 1, "a whole number that does not fit into 64 bits", "record a smaller number, or text")])
def test_a_plain_value_that_no_exporter_can_write(value, said, fix):
    """The exporter of the SDK leaves out the whole attribute and only says so in its log."""
    assert [(f.level, f.message, f.fix) for f in lint_span(make_span("chat gpt-x", {**GOOD_CHAT, "team": value}))[0]] == [("error", f"team holds {said}", fix)]
    if isinstance(value, str):
        assert [repair for _, _, repair in told(read(gen_ai__response__id={"stringValue": value}))] == [fix]


PRINTED = {"name": "chat gpt-x", "context": {"trace_id": "0x5b8efff798038103d269b633813fc60c", "span_id": "0xeee19b7ec3c1b174", "trace_state": "[]"},
           "kind": "SpanKind.CLIENT", "parent_id": "0xeee19b7ec3c1b173", "start_time": "2026-01-01T00:00:00.000000Z", "end_time": "2026-01-01T00:00:01.500000Z",
           "status": {"status_code": "UNSET"}, "attributes": GOOD_CHAT, "events": [], "links": [], "resource": {"attributes": {"service.name": "bot"}, "schema_url": ""}}


def test_what_the_console_exporter_prints(tmp_path, capsys):
    failed = {**PRINTED, "parent_id": None, "status": {"status_code": "ERROR", "description": "x"}, "attributes": {**GOOD_CHAT, TOKENS: 17.0}}
    path = save(tmp_path, json.dumps(PRINTED, indent=4) + "\n" + json.dumps(failed, indent=4) + "\n")
    first, second = load_spans(path)
    assert first == Span("chat gpt-x", "client", GOOD_CHAT, first.types, "eee19b7ec3c1b174", "eee19b7ec3c1b173", "5b8efff798038103d269b633813fc60c",
                         resource={"service.name": "bot"}, start=1_767_225_600_000_000_000, end=1_767_225_601_500_000_000)
    assert first.types[TOKENS] == "int" and [f.code for f in lint([first]).findings] == ["orphan-span"]
    assert second.error and second.parent_id == "" and {f.code for f in lint([second]).findings} == {"missing-error-type", "wrong-type"}
    [running] = load_spans(save(tmp_path, json.dumps({**PRINTED, "end_time": None})))
    assert running.start == first.start and running.end == 0
    assert main(["check", str(save(tmp_path, json.dumps(PRINTED)))]) == 0 and "1 span, 1 GenAI span, 0 errors" in capsys.readouterr().out


@pytest.mark.parametrize("value", [True, 17.7, "17", 2**63, [17], {"a": 1}, "many", b"17"])
@pytest.mark.parametrize("key", [TOKENS, "gen_ai.request.temperature", "gen_ai.request.stream", "gen_ai.response.id", "gen_ai.response.finish_reasons", "gen_ai.provider.name"])
def test_the_form_in_a_repair_is_the_right_one(key, value):
    """Whoever writes what the sentence shows gets no finding for it."""
    for finding in lint_span(make_span("chat gpt-x", {**GOOD_CHAT, key: value}))[0]:
        form = re.search(r"in OTLP JSON (?:like )?(.+)$", finding.fix)
        if finding.attribute == key and form:
            raw = json.loads("{" + form[1] + "}")
            findings = [f for f in lint(read(**{key.replace(".", "__"): raw})).findings if f.attribute == key]
            assert findings == [], (value, finding.fix)


def test_ids_of_any_letter_case_belong_together():
    parent, child = span("a", "ab", None, 1, {}), span("b", "cd", "ab", 1, {})
    parent |= {"spanId": ident("ab").upper(), "traceId": ident("t1", 32).upper()}
    assert [f.code for f in lint(spans_from_otlp(trace([parent, child]))).findings] == []
    assert math.isclose(lint(spans_from_otlp(trace([parent, child]))).correctness, 0)  # nothing in them is about GenAI
