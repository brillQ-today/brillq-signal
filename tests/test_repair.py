"""Every finding says what to write instead, and whoever does that gets no further finding for it."""

import json
import re

import pytest
from test_signal import GOOD_CHAT, attr, save, span, trace

from brillq_signal import conventions, lint, lint_span, load_spans, make_span, spans_from_otlp
from brillq_signal.cli import main
from brillq_signal.content import problem
from brillq_signal.repair import CONTENT, SOURCES, TYPES
from brillq_signal.rules import Conventions, versions

CONV = conventions()
ATTRIBUTES = CONV["attributes"]
SAID = "My card number is 4111"
VALUES = {"int": 5, "double": 0.5, "boolean": True, "string[]": ["a"]}
MANY = [  # every type of span with nothing but its operation, and everything that can be wrong in the values of one
    *(make_span("x", {"gen_ai.operation.name": name}, kind=kind, error=True) for name, kinds in CONV["operations"].items() for kind in kinds),
    *(make_span("x", {"mcp.method.name": method}, kind=kind) for method in ("tools/call", "prompts/get", "resources/read") for kind in ("client", "server")),
    *(make_span("x", {"gen_ai.operation.name": "chat", key: value}) for key in ATTRIBUTES for value in (SAID, [SAID], {SAID: SAID}, 2.5, True, -5, 2**63, [{"role": SAID}])),
    make_span("x", {f"gen_ai.{role}.0.{part}": SAID for role in ("prompt", "completion") for part in ("role", "content", "tool_calls.0.name")}),
    make_span("x", {"gen_ai.our_own": SAID, "gen_ai.usage.input_token": 5, "gen_ai.operation.name": "chatt", "gen_ai.provider.name": "gateway"}, kind="server", ok=True),
    make_span("x", {"error.type": "timeout", "gen_ai.operation.name": "Chat", "gen_ai.provider.name": "OpenAI"}),
    *spans_from_otlp(trace([{"name": SAID, "kind": "3", "traceId": SAID, "attributes": {SAID: SAID}, "events": [SAID], "status": {"code": SAID, "message": 5}}, {"name": ""},
                            span("x", "1", "9", 1, {"gen_ai.operation.name": "execute_tool"}), span("x", "1", None, 1, {}) | {"startTimeUnixNano": "2"}], service=False))]


def test_every_finding_says_what_to_do_in_one_sentence():
    findings = lint(MANY).findings
    assert len({finding.code for finding in findings}) > 20
    for finding in findings:
        assert finding.fix and "\n" not in finding.fix and not finding.fix.endswith(".") and "None" not in finding.fix, finding


def test_no_sentence_tells_what_somebody_said():
    """What people and models wrote stays out of reports and logs. Names are told: of spans, attributes, models, providers and operations."""
    for one in MANY:
        for finding in lint_span(one)[0]:
            if finding.code not in ("span-name", "custom-value", "unknown-operation", "wrong-value") and finding.span != SAID:
                assert "4111" not in (finding.message + finding.fix).replace(f".{SAID}", ""), finding


@pytest.mark.parametrize(("key", "value", "provider"), [
    ("gen_ai.system", "openai", "openai"), ("gen_ai.system", "OpenAI", "openai"), ("gen_ai.provider.nam", "openai", "openai"),
    ("gen_ai.provider.name", "az.ai.inference", "azure.ai.inference"), ("gen_ai.system", "az.ai.inference", "azure.ai.inference")])
def test_the_rules_of_a_provider_hold_under_its_old_name_too(key, value, provider):
    """Otherwise the same span would miss more after the repair than before."""
    model = {name: each for name, each in GOOD_CHAT.items() if name not in ("gen_ai.provider.name", "openai.api.type")}
    before, after = (lint([make_span("chat gpt-x", {**model, **recorded})]) for recorded in ({key: value}, {"gen_ai.provider.name": provider}))
    missing = {finding.attribute for finding in after.findings if finding.about == "missing"}
    assert missing == {"openai.api.type" if provider == "openai" else "azure.resource_provider.namespace"}
    assert {finding.attribute for finding in before.findings if finding.about == "missing"} == missing | ({"gen_ai.provider.name"} if key != "gen_ai.provider.name" else set())
    assert before.correctness < after.correctness == 100 and before.completeness <= after.completeness


def follow(attributes, key):
    """The attributes after doing what the finding about this one says."""
    [fix] = [f.fix for f in lint_span(make_span("x", attributes))[0] if f.attribute == key and f.about == "wrong"]
    right = dict(attributes)
    value = right.pop(key)
    given = re.fullmatch(r"record (\S+) = (.+) in its place", fix)
    renamed = re.match(r"give it the name ([^ ,]+)", fix)
    if given:
        right[given[1]] = json.loads(given[2])
    elif renamed:
        right[renamed[1]] = value
    else:
        assert fix.startswith(("leave it out", "record the messages in ")), fix
    return right, given[1] if given else renamed[1] if renamed else None


@pytest.mark.parametrize("old", [key for key, meta in ATTRIBUTES.items() if "deprecated" in meta])
def test_outdated_names(old):
    """The name that takes its place, with the value in the form that it has there: a list of values may be written anew."""
    spelt = ATTRIBUTES[old]["deprecated"].get("values", {})
    for value in (*spelt, VALUES.get(ATTRIBUTES[old]["type"], "text")):
        right, current = follow({"gen_ai.operation.name": "chat", old: value}, old)
        assert old not in right and (current is None or right[current] == spelt.get(value, value))
        assert [f for f in lint_span(make_span("x", right))[0] if f.about == "wrong" and f.attribute in (old, current)] == []


@pytest.mark.parametrize(("name", "value", "fix"), [
    ("gen_ai.system", "xai", 'record gen_ai.provider.name = "x_ai" in its place'),
    ("gen_ai.system", "vertex_ai", 'record gen_ai.provider.name = "gcp.vertex_ai" in its place'),
    ("gen_ai.system", "OpenAI", 'record gen_ai.provider.name = "openai" in its place'),
    ("gen_ai.system", "our-gateway", "give it the name gen_ai.provider.name"),
    ("gen_ai.openai.request.response_format", "json_schema", 'record gen_ai.output.type = "json" in its place'),
    ("gen_ai.usage.prompt_tokens", "120", "record gen_ai.usage.input_tokens = 120 in its place"),
    ("gen_ai.usage.prompt_tokens", "many", 'give it the name gen_ai.usage.input_tokens, and record a whole number, in OTLP JSON like "intValue": "100"'),
    ("gen_ai.usage.input_token", 120, "record gen_ai.usage.input_tokens = 120 in its place"),
    ("gen_ai.request.temperatur", 1, "record gen_ai.request.temperature = 1.0 in its place"),
    ("gen_ai.request.streem", "true", "record gen_ai.request.stream = true in its place"),
    ("gen_ai.token.type", "input", "leave it out"),
    ("gen_ai.our_own.thing", 5, "name it outside of what belongs to the conventions, such as my_app.our_own.thing"),
    ("gen_ai.prompt.0.content", "hi", 'record the messages in gen_ai.input.messages as [{"role": "user", "parts": [{"type": "text", "content": "..."}]}], or leave them out')])
def test_names_that_are_outdated_or_misspelt(name, value, fix):
    assert fix in [f.fix for f in lint_span(make_span("x", {name: value}))[0] if f.attribute == name]


def test_a_value_under_an_outdated_name_is_not_to_be_looked_for():
    [missing] = [f for f in lint_span(make_span("chat", {"gen_ai.operation.name": "chat", "gen_ai.system": "openai"}))[0] if f.attribute == "gen_ai.provider.name"]
    assert missing.code == "missing-required" and missing.fix == 'gen_ai.system holds it: record gen_ai.provider.name = "openai" in its place'
    both = make_span("chat", {"gen_ai.operation.name": "chat", "gen_ai.system": "openai", "gen_ai.provider.name": "openai"})
    assert [f.fix for f in lint_span(both)[0] if f.attribute == "gen_ai.system"] == ["leave it out, gen_ai.provider.name is there"]


@pytest.mark.parametrize(("key", "value", "fix"), [
    ("gen_ai.usage.input_tokens", "17", 'record the whole number 17, in OTLP JSON "intValue": "17"'),
    ("gen_ai.usage.input_tokens", 17.0, 'record the whole number 17, in OTLP JSON "intValue": "17"'),
    ("gen_ai.usage.input_tokens", 17.7, 'record a whole number, in OTLP JSON like "intValue": "100"'),
    ("gen_ai.request.temperature", "0.2", 'record the number 0.2, in OTLP JSON "doubleValue": 0.2'),
    ("gen_ai.request.stream", "True", 'record the boolean true, in OTLP JSON "boolValue": true'),
    ("gen_ai.response.finish_reasons", "stop", 'record a list of texts, in OTLP JSON like "arrayValue": {"values": [{"stringValue": "stop"}]}'),
    ("gen_ai.operation.name", "Chat", 'record "chat"'),
    ("gen_ai.operation.name", "chatt", 'record "chat"'),
    ("gen_ai.provider.name", "gemini", 'record "gcp.gemini"')])
def test_values(key, value, fix):
    assert [f.fix for f in lint_span(make_span("chat gpt-x", {**GOOD_CHAT, key: value}))[0] if f.attribute == key and f.about == "wrong"] == [fix]


@pytest.mark.parametrize(("key", "value", "fix"), [
    ("gen_ai.input.messages", [{"role": "tool", "parts": [{"type": "text", "content": "a"}, {"type": "tool_call_response", "result": "b"}]}], 'add "response" to [0].parts[1]'),
    ("gen_ai.input.messages", [{"role": "user", "parts": "a"}], "write [0].parts as array"),
    ("gen_ai.input.messages", [{"parts": []}], 'add "role" to [0]'),
    ("gen_ai.input.messages", {"role": "user"}, 'record it like [{"role": "user", "parts": [{"type": "text", "content": "..."}]}]'),
    ("gen_ai.input.messages", "Where is my order?", 'record it like [{"role": "user", "parts": [{"type": "text", "content": "..."}]}]'),
    ("gen_ai.input.messages", '[{"role": "user", "parts": [{"type": "text", "content": "\\ud83d"}]}]', "shorten texts between two characters, not inside of one"),
    ("gen_ai.input.messages", '[{"role": "user", "parts": []}]', 'record the list itself, in OTLP JSON as "arrayValue"'),
    ("gen_ai.memory.records", [{"id": "1"}], 'add "content" to [0]')])
def test_recorded_content(key, value, fix):
    """A place inside of the value is named. Where the whole value is at fault, the sentence shows its form."""
    assert [f.fix for f in lint_span(make_span("x", {key: value}))[0] if f.attribute == key and f.code in ("wrong-content", "content-as-text")] == [fix]


def test_name_kind_and_status_of_a_span():
    chat = make_span("openai.chat", {**GOOD_CHAT, "error.type": "timeout"}, kind="internal", ok=True)
    assert {(f.code, f.attribute, f.fix) for f in lint_span(chat)[0]} == {
        ("span-name", "name", 'name it "chat gpt-x", after gen_ai.operation.name and gen_ai.request.model'),
        ("span-kind", "kind", 'start the span as client, in OTLP JSON "kind": 3'),
        ("status-not-error", "status", 'set the status to ERROR, in OTLP JSON "status": {"code": 2}, or leave error.type out when nothing failed'),
        ("status-ok", "status", 'do not set it, in OTLP JSON "status": {}')}


def test_the_forms_that_sentences_show_are_right():
    for version in versions():
        for key, schema in version["content"].items():
            assert problem(json.loads(CONTENT[key]), schema) is None, (version["version"], key)
    assert SOURCES.keys() <= ATTRIBUTES.keys() and {key for key in SOURCES if "deprecated" in ATTRIBUTES[key]} == {"gen_ai.system"}  # its name up to v1.36.0
    assert {meta["type"] for meta in ATTRIBUTES.values()} <= {*TYPES, "enum", "any"}
    later = Conventions({**CONV, "attributes": {**ATTRIBUTES, "gen_ai.vector": {"type": "double[]", "brief": "The vector.", "stability": "development"}}})
    [finding] = lint_span(make_span("chat gpt-x", {**GOOD_CHAT, "gen_ai.vector": "1, 2"}), later)[0]
    assert (finding.message, finding.fix) == ("gen_ai.vector should be double[], found string", "record it as double[]")


def test_the_repair_stands_in_every_output(tmp_path, capsys):
    path = save(tmp_path, json.dumps(trace([span("chat gpt-x", "1", None, 3, {**GOOD_CHAT, "gen_ai.usage.input_tokens": "17"})])))
    fix = 'record the whole number 17, in OTLP JSON "intValue": "17"'
    assert main(["check", str(path), "--report", str(tmp_path / "r.html")]) == 1
    assert f"found string\n    fix: {fix}\n" in capsys.readouterr().out
    assert "record the whole number 17" in (tmp_path / "r.html").read_text(encoding="utf-8")
    main(["check", str(path), "--json"])
    assert [f["fix"] for f in json.loads(capsys.readouterr().out)["findings"]] == [fix]
    main(["check", str(path), "--markdown"])
    assert f"found string | {fix} |" in capsys.readouterr().out
    assert [f.fix for f in lint(load_spans(path)).findings] == [fix]


def test_repairs_of_a_trace_make_it_right():
    """The mistakes of an exporter that writes each value as text, put right with nothing but what the findings say."""
    raw = span("chat gpt-x", "1", None, 3, {key: value if isinstance(value, str) else json.dumps(value) for key, value in GOOD_CHAT.items()})
    for _ in range(2):
        for finding in lint(spans_from_otlp(trace([raw]))).findings:
            form = re.search("in OTLP JSON (?:like )?(.+)$", finding.fix)[1]
            [entry] = [entry for entry in raw["attributes"] if entry["key"] == finding.attribute]
            entry["value"] = json.loads("{" + form + "}")
    report = lint(spans_from_otlp(trace([raw])))
    assert (report.findings, report.completeness, report.correctness) == ([], 100, 100)
    assert raw["attributes"][5] == attr("gen_ai.request.max_tokens", 512)
