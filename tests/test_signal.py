import json
import math
import re
import time

import pytest

from brillq_signal import (
    Span,
    conventions,
    lint,
    lint_span,
    load_spans,
    make_span,
    span_type,
    spans_from_otlp,
)
from brillq_signal.cli import main
from brillq_signal.lint import ONLY_WHEN_GIVEN, Report
from brillq_signal.spans import MISSING
from brillq_signal.visual import _SAID


def attr(key, value):
    if isinstance(value, bool):
        return {"key": key, "value": {"boolValue": value}}
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, float):
        return {"key": key, "value": {"doubleValue": value}}
    if isinstance(value, list):
        return {"key": key, "value": {"arrayValue": {"values": [{"stringValue": v} for v in value]}}}
    return {"key": key, "value": {"stringValue": value}}


def ident(short, digits=16):
    """A short name as the id of a span or of a trace."""
    return short.encode().hex().zfill(digits) if short else short


MESSAGES = '[{"role": "user", "parts": [{"type": "text", "content": "My card number is ..."}]}]'


def span(name, span_id, parent, kind, attrs, error=False):
    out = {"traceId": ident("t1", 32), "spanId": ident(span_id), "name": name, "kind": kind,
           "startTimeUnixNano": "1", "endTimeUnixNano": "2", "attributes": [attr(k, v) for k, v in attrs.items()]}
    if parent:
        out["parentSpanId"] = ident(parent)
    if error:
        out["status"] = {"code": 2}
    return out


GOOD_CHAT = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": "openai", "gen_ai.request.model": "gpt-x",
             "server.address": "api.openai.com", "server.port": 443, "gen_ai.request.max_tokens": 512,
             "gen_ai.request.temperature": 0.2, "gen_ai.request.top_p": 1.0, "gen_ai.request.stop_sequences": ["END"],
             "gen_ai.request.frequency_penalty": 0.0, "gen_ai.request.presence_penalty": 0.0,
             "gen_ai.response.id": "r1", "gen_ai.response.model": "gpt-x-2026",
             "gen_ai.response.finish_reasons": ["stop"], "gen_ai.usage.input_tokens": 120,
             "gen_ai.usage.output_tokens": 30, "openai.api.type": "chat_completions",
             "openai.response.system_fingerprint": "fp_1"}


def trace(spans, service=True):
    resource = {"attributes": [attr("service.name", "support-bot")]} if service else {}
    return {"resourceSpans": [{"resource": resource, "scopeSpans": [{"spans": spans}]}]}


def test_bundled_conventions():
    conv = conventions()
    assert conv["version"] == "v0.1.0"
    inference = conv["spans"]["gen_ai.client.inference"]
    assert inference["kind"] == "client"
    assert inference["attributes"]["gen_ai.operation.name"]["level"] == "required"
    assert conv["attributes"]["gen_ai.system"]["deprecated"]["replacement"] == "gen_ai.provider.name"


def test_span_types():
    assert span_type(make_span("chat m", {"gen_ai.operation.name": "chat"})) == "gen_ai.client.inference"
    assert span_type(make_span("invoke_agent a", {"gen_ai.operation.name": "invoke_agent"}, kind="internal")) == \
        "gen_ai.invoke_agent.internal"
    assert span_type(make_span("invoke_agent a", {"gen_ai.operation.name": "invoke_agent"})) == "gen_ai.client.invoke_agent"
    assert span_type(make_span("tools/call x", {"mcp.method.name": "tools/call"})) == "mcp.client"
    assert span_type(make_span("GET /", {"http.method": "GET"})) is None


def test_compliant_chat_span_has_no_errors():
    findings, tally = lint_span(make_span("chat gpt-x", GOOD_CHAT))
    assert [f for f in findings if f.level in ("error", "warning")] == []
    assert all(tally.required.values()) and all(tally.recommended.values()) and all(tally.values.values())


def test_common_mistakes_are_reported():
    attrs = dict(GOOD_CHAT)
    attrs.pop("gen_ai.provider.name")
    attrs["gen_ai.system"] = "openai"
    attrs["gen_ai.usage.prompt_tokens"] = 120
    attrs["gen_ai.usage.input_token"] = 120
    attrs["gen_ai.request.max_tokens"] = "512"
    attrs["gen_ai.input.messages"] = "[...]"
    findings, _ = lint_span(make_span("openai.chat", attrs, kind="internal", error=True))
    codes = {(f.level, f.code) for f in findings}
    assert ("error", "missing-required") in codes
    assert ("warning", "deprecated-attribute") in codes
    assert ("warning", "unknown-attribute") in codes
    assert ("error", "wrong-type") in codes
    assert ("error", "missing-error-type") in codes
    assert ("warning", "span-name") in codes
    assert ("info", "content-captured") in codes
    fixes = {f.attribute: f.fix for f in findings}
    assert fixes["gen_ai.system"] == 'record gen_ai.provider.name = "openai" in its place'
    assert fixes["gen_ai.usage.input_token"] == "leave it out, gen_ai.usage.input_tokens is there"


def test_enum_case_and_span_kind():
    attrs = dict(GOOD_CHAT, **{"gen_ai.provider.name": "OpenAI"})
    findings, _ = lint_span(make_span("chat gpt-x", attrs, kind="server"))
    codes = {f.code for f in findings}
    assert "enum-case" in codes and "span-kind" in codes


@pytest.mark.parametrize(("operation", "provider", "kind", "fine"), [
    ("chat", "openai", "client", True), ("chat", "openai", "internal", False), ("chat", "Ollama", "internal", False),
    ("chat", "my_model", "internal", True), ("chat", None, "internal", True), ("chat", "my_model", "server", False),
    ("search_memory", None, "internal", True), ("search_memory", "aws.bedrock", "internal", False),
    ("embeddings", "my_model", "internal", False), ("execute_tool", None, "internal", True), ("execute_tool", None, "client", False)])
def test_a_model_in_the_same_process_may_be_an_internal_span(operation, provider, kind, fine):
    findings, _ = lint_span(make_span(operation, {"gen_ai.operation.name": operation, "gen_ai.provider.name": provider}, kind=kind))
    assert ("span-kind" not in {f.code for f in findings}) == fine


def test_tool_span_and_trace_level_checks(tmp_path):
    spans = [
        span("invoke_agent support", "a1", None, 1, {"gen_ai.operation.name": "invoke_agent",
                                                    "gen_ai.agent.name": "support"}),
        span("chat gpt-x", "c1", "a1", 3, GOOD_CHAT),
        span("execute_tool search", "t1", "a1", 1, {"gen_ai.operation.name": "execute_tool",
                                                   "gen_ai.tool.name": "search", "gen_ai.tool.type": "function"}),
        span("execute_tool lookup", "t2", "zz", 1, {"gen_ai.operation.name": "execute_tool",
                                                   "gen_ai.tool.name": "lookup"}, error=True),
        span("GET /health", "h1", None, 2, {"http.request.method": "GET"}),
    ]
    path = tmp_path / "trace.json"
    path.write_text(json.dumps(trace(spans)), encoding="utf-8")
    report = lint(load_spans(path))
    assert report.spans == 5 and report.genai_spans == 4
    assert report.by_type["gen_ai.execute_tool"] == 2
    codes = {f.code for f in report.findings}
    assert {"orphan-span", "missing-error-type"} <= codes
    assert 0 < report.completeness < 100 and report.correctness == 100
    assert "| missing | error | missing-error-type | 1 | execute_tool lookup: the span failed (status ERROR) but has no error.type | record the class" in report.to_markdown()


def test_jsonl_and_missing_service_name(tmp_path):
    lines = [json.dumps(trace([span("chat gpt-x", "c1", None, 3, GOOD_CHAT)], service=False)),
             json.dumps(trace([span("chat gpt-x", "c2", None, 3, GOOD_CHAT)], service=False))]
    path = tmp_path / "export.jsonl"
    path.write_text("\n".join(lines), encoding="utf-8")
    report = lint(load_spans(path))
    assert report.genai_spans == 2
    assert any(f.code == "missing-service-name" for f in report.findings)


def test_cli(tmp_path, capsys):
    good = tmp_path / "good.json"
    good.write_text(json.dumps(trace([span("chat gpt-x", "c1", None, 3, GOOD_CHAT)])), encoding="utf-8")
    assert main(["check", str(good)]) == 0
    assert capsys.readouterr().out.splitlines()[1:3] == [
        "completeness 100/100: 0 of the 12 attributes that the conventions ask for are missing",
        "correctness 100/100: 0 of the 21 recorded values are wrong"]
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(trace([span("llm", "c1", None, 3, {"gen_ai.operation.name": "chat"})])), encoding="utf-8")
    assert main(["check", str(bad)]) == 1
    for option in ("--min-completeness", "--min-correctness"):
        assert main(["check", str(good), option, "101"]) == 1 and main(["check", str(good), option, "100"]) == 0
    capsys.readouterr()
    assert main(["check", str(bad), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["errors"] >= 1 and data["conventions"] == "v0.1.0"
    assert main(["conventions"]) == 0
    assert "gen_ai.client.inference" in capsys.readouterr().out


# Reading exports -----------------------------------------------------------------------------

def save(tmp_path, content):
    path = tmp_path / "export.json"
    path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
    return path


CHAT = [span("chat gpt-x", "c1", "a1", 3, GOOD_CHAT)]


@pytest.mark.parametrize("encode", [
    lambda doc: json.dumps(doc),
    lambda doc: json.dumps(doc, indent=2).replace("\n", "\r\n"),
    lambda doc: json.dumps(doc).encode("utf-8-sig"),
    lambda doc: json.dumps(doc).encode("utf-16"),
    lambda doc: json.dumps([doc]),
    lambda doc: "\n\n" + json.dumps(doc) + "\n",
])
def test_encodings_and_layouts_of_an_export(tmp_path, encode):
    [loaded] = load_spans(save(tmp_path, encode(trace(CHAT))))
    assert (loaded.name, loaded.kind, loaded.span_id, loaded.parent_id, loaded.trace_id) == ("chat gpt-x", "client", ident("c1"), ident("a1"), ident("t1", 32))
    assert loaded.attributes == GOOD_CHAT and loaded.resource == {"service.name": "support-bot"} and loaded.broken == []


@pytest.mark.parametrize("text", ["\u0085", "\u2028", "\x1c"])
def test_several_requests_in_a_file(tmp_path, text):
    docs = [trace([span(f"a{text}b", "1", None, 3, {})]), {"resourceLogs": []}, trace([span("c", "2", None, 3, {})])]
    for separator, indent in (("\n", None), ("\r\n", None), ("\n", 1), ("", None)):
        content = separator.join(json.dumps(doc, ensure_ascii=text < " ", indent=indent) for doc in docs)
        assert [s.name for s in load_spans(save(tmp_path, content))] == [f"a{text}b", "c"]


def snake(value):
    if isinstance(value, dict):
        return {re.sub("[A-Z]", lambda m: "_" + m[0].lower(), key): snake(item) for key, item in value.items()}
    return [snake(item) for item in value] if isinstance(value, list) else value


def test_field_names_in_snake_case():
    values = [{"stringValue": "s"}, {"boolValue": False}, {"intValue": "9007199254740993"}, {"intValue": 5}, {"doubleValue": 0.5},
              {"doubleValue": 1}, {"bytesValue": "AA=="}, {"arrayValue": {"values": [{"intValue": "1"}, {"intValue": 2}]}},
              {"arrayValue": {"values": [{"intValue": 1}, {"stringValue": "a"}]}}, {"arrayValue": {}}, {}, None,
              {"kvlistValue": {"values": [{"key": "k", "value": {"arrayValue": {"values": [{"boolValue": True}]}}}]}},
              {"stringValue": ""}]
    doc = trace([{**span("x", "2", "1", 2, {}, error=True), "attributes": [{"key": str(i), "value": v} for i, v in enumerate(values)]}])
    for data in (doc, snake(doc)):
        [loaded] = spans_from_otlp(data)
        assert loaded.error and loaded.parent_id == ident("1") and loaded.kind == "server"
        assert list(loaded.attributes.values()) == [
            "s", False, 9007199254740993, 5, 0.5, 1, "AA==", [1, 2], [1, "a"], [], None, None, {"k": [True]}, ""]
        assert list(loaded.types.values()) == ["string", "boolean", "int", "int", "double", "double", "bytes", "int[]", "mixed[]",
                                               "array", "empty", "empty", "map", "string"]
        assert [f.attribute for f in loaded.broken] == ([] if data is doc else ["names of fields"])  # OTLP JSON knows lowerCamelCase only


@pytest.mark.parametrize("data", [
    {"resourceSpans": None}, {"resourceSpans": []}, {"resourceSpans": [{"scopeSpans": None}]},
    {"resourceSpans": [{"resource": None, "scopeSpans": [{"spans": None}]}]}])
def test_unset_fields_mean_no_spans(data):
    assert spans_from_otlp(data) == []


def test_spans_with_unset_fields():
    raw = {"name": None, "kind": None, "status": None, "attributes": None, "parentSpanId": None, "traceId": None}
    [empty] = spans_from_otlp({"resourceSpans": [{"instrumentationLibrarySpans": [{"spans": [raw]}]}]})
    assert (empty.name, empty.kind, empty.attributes, empty.error, empty.parent_id) == ("", "unspecified", {}, False, "")
    kinds = [spans_from_otlp(trace([{"kind": k}]))[0].kind for k in (0, 1, "3", "SPAN_KIND_CLIENT", "Server", 9)]
    assert kinds == ["unspecified", "internal", "client", "client", "server", "unspecified"]
    codes = [spans_from_otlp(trace([{"status": {"code": c}}]))[0].error for c in (0, 1, 2, "STATUS_CODE_ERROR", "STATUS_CODE_OK")]
    assert codes == [False, False, True, True, False]
    assert spans_from_otlp(trace([{"parentSpanId": "0000000000000000"}]))[0].parent_id == ""


@pytest.mark.parametrize(("content", "message"), [
    ("", "holds no OTLP traces"), ("{}", "holds no OTLP traces"), ('[{"name": "x"}]', "holds no OTLP traces"), ("5", "holds no OTLP traces"),
    ('{"resourceSpans": []}\n{"resourceSp', "is not valid JSON (Unterminated string starting at at line 2, column 2)"),
    (b"\xff\xfe\xfd", "is not"), (b'{"a": "\xe9"}', "is not UTF-8 text")])
def test_files_that_are_not_an_export_do_not_pass(tmp_path, capsys, content, message):
    path = save(tmp_path, content)
    assert main(["check", str(path)]) == 2
    error = capsys.readouterr().err
    assert message in error and str(path) in error


def test_patterns_are_filled_in(tmp_path, capsys):
    for name in ("b.json", "a.json", "[x].json"):
        (tmp_path / name).write_text(json.dumps(trace(CHAT)), encoding="utf-8")
    assert main(["check", str(tmp_path / "?.json")]) == 0
    assert capsys.readouterr().out.startswith("2 spans")
    assert main(["check", str(tmp_path / "[x].json")]) == 0
    assert capsys.readouterr().out.startswith("1 span, 1 GenAI span, 0 errors")
    assert main(["check", str(tmp_path / "none*.json")]) == 2


# Rules ---------------------------------------------------------------------------------------

def found(attributes, name="x", **options):
    """The findings above info for one span, as (code, message)."""
    return {(f.code, f.message) for f in lint_span(make_span(name, attributes, **options))[0] if f.level != "info"}


def chat(**changes):
    return {**GOOD_CHAT, **{key.replace("__", "."): value for key, value in changes.items()}}


def test_a_span_without_an_operation_is_reported():
    bare = {k: v for k, v in GOOD_CHAT.items() if k != "gen_ai.operation.name"}
    report = lint([make_span("chat gpt-x", bare), make_span("GET /", {"gen_ai.conversation.id": "1", "http.request.method": "GET"})])
    assert report.genai_spans == 1 and report.by_type == {"unknown": 1}
    assert (report.asked, report.missing) == (2, 1)  # the operation is missing, the name of the service is not
    assert [f.message for f in report.errors] == ["gen_ai.operation.name is required on GenAI spans"]
    both = lint([make_span("chat gpt-x", bare), make_span("chat gpt-x", GOOD_CHAT)])
    assert (both.asked, both.missing) == (13, 1) and both.completeness == math.floor(10 * (60 * 5 / 6 + 40)) / 10


def test_an_unknown_operation_asks_for_nothing():
    for operation, code, wrong in (("divine", "custom-value", 0), ("chatt", "unknown-operation", 1)):
        unknown = make_span("x", {"gen_ai.operation.name": operation})
        report = lint([unknown])
        assert report.completeness == 0 and report.asked == 0 and {f.code for f in report.findings} == {code}
        assert (report.values, report.wrong, report.correctness) == (2, wrong, 50 * (2 - wrong))  # the operation, and the status of the span
        assert "  unknown: 1, without an operation that the conventions know" in str(report).splitlines()
        both = lint([unknown, make_span("chat gpt-x", GOOD_CHAT)])
        assert both.completeness == 100 and both.wrong == wrong


def test_every_operation_of_the_conventions_has_a_span_type():
    conv = conventions()
    for operation in conv["attributes"]["gen_ai.operation.name"]["members"]:
        for kind in ("client", "internal"):
            for spelling in (operation, operation.upper()):
                assert span_type(make_span("x", {"gen_ai.operation.name": spelling}, kind=kind)) in conv["spans"], operation
    assert span_type(make_span("x", {"a2a.method.name": "GetTask"}, kind="server")) == "a2a.server"
    assert span_type(make_span("x", {"gen_ai.operation.name": ["chat"]})) == "unknown"


def test_completeness_is_the_documented_formula():
    required = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "m"}
    report = lint([make_span("chat m", required)])
    assert report.completeness == 45  # three of four required ones (service.name is there), none of the recommended
    recommended = sum(1 for key, rule in conventions()["spans"]["gen_ai.client.inference"]["attributes"].items()
                      if rule["level"] == "recommended" and not rule["condition"] and key not in ONLY_WHEN_GIVEN)
    one = lint([make_span("chat m", {**required, "gen_ai.provider.name": "x_ai", "gen_ai.usage.input_tokens": 0})])
    assert one.completeness == math.floor(10 * (60 + 40 / recommended)) / 10
    tool = lint([make_span("execute_tool", {"gen_ai.operation.name": "execute_tool"}, kind="internal")])
    assert tool.completeness == math.floor(1000 * 2 / 3) / 10  # nothing is recommended, so the required ones decide


TEXT = {key: value if isinstance(value, str) else json.dumps(value) for key, value in GOOD_CHAT.items()}


def test_a_complete_trace_with_wrong_types_is_not_correct(tmp_path, capsys):
    """An exporter that writes every value as text leaves nothing out, and no sum of its token counts works."""
    path = save(tmp_path, json.dumps(trace([span("chat gpt-x", "1", None, 3, TEXT)])))
    report = lint(load_spans(path))
    wrong = {key for key, value in GOOD_CHAT.items() if not isinstance(value, str)}
    assert report.completeness == 100 and report.missing == 0
    assert report.wrong == len(wrong) == 10 and report.values == len(GOOD_CHAT) + 3
    assert report.correctness == math.floor(1000 * (len(GOOD_CHAT) - 7) / (len(GOOD_CHAT) + 3)) / 10
    assert {f.attribute for f in report.errors} == wrong and {f.code for f in report.errors} == {"wrong-type"}
    assert main(["check", str(path), "--min-completeness", "100"]) == 1
    out = capsys.readouterr().out
    assert "completeness 100/100: 0 of" in out and "correctness 52.3/100: 10 of the 21 recorded values are wrong" in out


def test_each_finding_lowers_the_score_that_it_is_about():
    """Completeness is 100 when nothing is missing and correctness when nothing is wrong, and not otherwise."""
    good = {"name": "chat gpt-x", "attributes": GOOD_CHAT}
    cases = {
        "missing-required": {"attributes": {k: v for k, v in GOOD_CHAT.items() if k != "gen_ai.request.model"}, "name": "chat"},
        "missing-recommended": {"attributes": {k: v for k, v in GOOD_CHAT.items() if k != "gen_ai.usage.output_tokens"}},
        "missing-conditional": {"attributes": {k: v for k, v in GOOD_CHAT.items() if k != "server.port"}},
        "missing-error-type": {"error": True},
        "wrong-format": {"attributes": chat(gen_ai__request__seed=2**70)},
        "wrong-type": {"attributes": chat(gen_ai__usage__input_tokens="120")},
        "wrong-content": {"attributes": chat(gen_ai__input__messages="Hi")},
        "wrong-value": {"attributes": chat(server__address="https://api.openai.com/v1")},
        "enum-case": {"attributes": chat(gen_ai__provider__name="OpenAI")},
        "outdated-value": {"attributes": {**chat(gen_ai__provider__name="gemini"), "openai.api.type": None}},
        "unknown-operation": {"attributes": {"gen_ai.operation.name": "chatt"}},
        "deprecated-attribute": {"attributes": chat(gen_ai__system="openai")},
        "unknown-attribute": {"attributes": chat(gen_ai__usage__input_token=120)},
        "out-of-range": {"attributes": chat(gen_ai__usage__input_tokens=-1)},
        "contradiction": {"attributes": chat(gen_ai__usage__cache_read__input_tokens=10**6)},
        "not-wanted": {"attributes": chat(gen_ai__conversation__compacted=False)},
        "span-name": {"name": "llm"}, "span-kind": {"kind": "server"}, "status-ok": {"ok": True},
        "status-not-error": {"attributes": {**GOOD_CHAT, "error.type": "timeout"}},
    }
    reports = {code: lint([make_span(**{**good, **changes})]) for code, changes in {None: {}, **cases}.items()}
    reports["broken-tree"] = lint([Span("chat gpt-x", "client", GOOD_CHAT, span_id="1", parent_id="1", resource={"service.name": "bot"})])
    assert set(reports) - {None} == (MISSING | set(_SAID)) - {"missing-service-name"}  # and so the picture has words for each
    for code, report in reports.items():
        about = {f.about for f in report.findings} - {"note"}
        assert about == ({"missing" if code.startswith("missing") else "wrong"} if code else set()), code
        assert code is None or code in {f.code for f in report.findings}
        assert (report.missing > 0) == ("missing" in about) and (report.wrong > 0) == ("wrong" in about)
        assert (report.correctness < 100) == (report.wrong > 0), code
        assert code == "unknown-operation" or (report.completeness < 100) == (report.missing > 0), code
    nameless = lint([Span("chat gpt-x", "client", GOOD_CHAT)])
    assert {f.code for f in nameless.warnings} == {"missing-service-name"} and nameless.missing == 1 and nameless.completeness < 100


def test_several_findings_about_one_value_count_once():
    report = lint([make_span("chat gpt-x", {**GOOD_CHAT, "gen_ai.operation.name": ["chat"], "error.type": "x"}, ok=True)])
    assert {f.code for f in report.warnings} == {"status-ok", "status-not-error"} and report.values == len(GOOD_CHAT) + 2
    assert report.wrong == 2  # the operation and the status; without an operation nothing says what kind and name should be


def test_one_wrong_value_among_many_is_not_rounded_away():
    spans = [make_span("chat gpt-x", GOOD_CHAT) for _ in range(200)]
    assert lint([*spans, make_span("chat", GOOD_CHAT)]).correctness == 99.9
    assert lint([*spans, make_span("chat gpt-x", {**GOOD_CHAT, "gen_ai.response.id": ""})]).completeness == 99.9


def test_values_of_other_spans_and_other_people_are_not_judged():
    other = lint([make_span("GET /", {"http.request.method": "GET", "server.port": "443", "error.type": "500"})])
    assert other.values == 0 and other.findings == [] and other.correctness == other.completeness == 0
    agent = lint([make_span("GET /", {"gen_ai.agent.name": 5, "server.port": "443"})])
    assert (agent.values, agent.wrong, agent.asked) == (1, 1, 0)  # the name of the agent is one of the conventions
    assert lint([make_span("chat gpt-x", {**GOOD_CHAT, "team": 1, "gen_ai.response.model": None})]).values == len(GOOD_CHAT) + 2


def test_the_printed_score_can_be_used_as_the_limit(tmp_path, capsys):
    path = save(tmp_path, json.dumps(trace([span("chat", "1", None, 3, {"gen_ai.operation.name": "chat", "gen_ai.request.model": "m",
                                                                        "gen_ai.provider.name": "x_ai", "gen_ai.response.id": "1"})])))
    main(["check", str(path)])
    out = capsys.readouterr().out
    main(["check", str(path), "--markdown"])
    markdown = capsys.readouterr().out
    for score, option in (("completeness", "--min-completeness"), ("correctness", "--min-correctness")):
        shown = re.search(rf"{score} ([\d.]+)/100", out)[1]
        assert "." in shown and f"{score} {shown}/100" in markdown
        assert main(["check", str(path), option, shown]) == 0
        assert main(["check", str(path), option, str(float(shown) + 0.1)]) == 1


def test_rules_of_the_providers():
    without_model = {k: v for k, v in GOOD_CHAT.items() if k != "gen_ai.request.model"}
    assert ("missing-required", "gen_ai.request.model is required on gen_ai.client.inference spans") in found(without_model)
    assert ("missing-conditional", "gen_ai.request.model is missing (required if available)") in found(
        {**without_model, "gen_ai.provider.name": "x_ai"})
    assert found(GOOD_CHAT, "chat gpt-x") == set()
    for key in ("openai.api.type", "server.address"):
        without = {k: v for k, v in GOOD_CHAT.items() if k not in (key, "server.port")}
        for provider in ("openai", "OpenAI"):
            told = found({**without, "gen_ai.provider.name": provider}, "chat gpt-x")
            assert ("missing-recommended", f"{key} is recommended on gen_ai.client.inference spans") in told
    fetch = {"gen_ai.operation.name": "fetch_response", "gen_ai.response.id": "1"}
    api_type = ("missing-recommended", "openai.api.type is recommended on gen_ai.fetch_response.client spans")
    assert api_type in found({**fetch, "gen_ai.provider.name": "openai"})
    assert api_type not in found({**fetch, "gen_ai.provider.name": "anthropic"})


def test_the_port_is_optional_where_the_provider_says_so():
    no_port = {k: v for k, v in GOOD_CHAT.items() if k != "server.port"}
    message = ("missing-conditional", "server.port is required when server.address is set")
    assert message in found(no_port)
    assert message not in found({**no_port, "gen_ai.provider.name": "azure.ai.inference"})
    assert message not in found({k: v for k, v in no_port.items() if k != "server.address"})


def test_conditions_that_the_span_answers():
    agent = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "a"}
    usage = ("missing-recommended", "gen_ai.usage.input_tokens is recommended on gen_ai.invoke_agent.internal spans")
    assert usage in found(agent, "invoke_agent a", kind="internal")
    assert found({**agent, "gen_ai.operation.name": "invoke_workflow"}, "invoke_workflow a", kind="internal") == set()
    first = ("missing-recommended", "gen_ai.response.time_to_first_chunk is recommended on gen_ai.client.inference spans")
    assert first in found(chat(gen_ai__request__stream=True)) and first not in found(chat(gen_ai__request__stream=False))
    port = ("missing-recommended", "client.port is recommended on mcp.server spans")
    assert port in found({"mcp.method.name": "ping", "client.address": "x"}, kind="server")
    assert port not in found({"mcp.method.name": "ping"}, kind="server")
    model = "gen_ai.request.model is missing (required if available)"
    assert model not in {m for _, m in found({"gen_ai.operation.name": "retrieval", "gen_ai.data_source.id": "d"})}


@pytest.mark.parametrize(("method", "needs"), [
    ("tools/call", {"gen_ai.tool.name", "gen_ai.operation.name"}), ("prompts/get", {"gen_ai.prompt.name"}),
    ("resources/read", {"mcp.resource.uri"}), ("tools/list", set())])
def test_mcp_requests_name_their_subject(method, needs):
    base = {"mcp.method.name": method, "mcp.protocol.version": "2025-11-25", "network.transport": "pipe"}
    assert {m.split(" ")[0] for _, m in found(base, method)} == needs
    assert found({**base, **dict.fromkeys(needs, "x"), **({"gen_ai.operation.name": "execute_tool"} if method == "tools/call" else {})},
                 method if needs in (set(), {"mcp.resource.uri"}) else f"{method} x") == set()


def test_span_names():
    def name_for(attributes, name, **options):
        return next((m for code, m in found(attributes, name, **options) if code == "span-name"), None)

    call = {"mcp.method.name": "tools/call", "gen_ai.tool.name": "search"}
    assert name_for(call, "tools/call search") is None
    for wrong in ("tools/call", "tools/call other", "tools/callsearch"):
        assert name_for(call, wrong) == "span name should be 'tools/call search'"
    assert name_for({"mcp.method.name": "tools/call"}, "tools/call search") is None
    assert name_for({"mcp.method.name": "tools/call"}, "search") == "span name should be 'tools/call'"
    agent = {"gen_ai.operation.name": "invoke_agent"}
    assert name_for(agent, "invoke_agent") is None
    assert name_for({**agent, "gen_ai.agent.name": "a"}, "invoke_agent") == "span name should be 'invoke_agent a'"
    task = {"a2a.method.name": "GetTask"}
    assert name_for(task, "POST /", kind="server") == "span name should be 'GetTask'"
    assert name_for({**task, "http.request.method": "POST"}, "POST /", kind="server") is None


@pytest.mark.parametrize(("name", "intended"), [
    ("gen_ai.usage.input_token", "gen_ai.usage.input_tokens"), ("gen_ai.response.finish_reason", "gen_ai.response.finish_reasons"),
    ("gen_ai.request.temprature", "gen_ai.request.temperature"), ("gen_ai.request.model_name", "gen_ai.request.model"),
    ("gen_ai.tool.arguments", "gen_ai.tool.call.arguments"), ("gen_ai.request.top_P", "gen_ai.request.top_p"),
    ("gen_ai.usage.prompt_token", "gen_ai.usage.input_tokens"),  # the replacement of the deprecated name
    ("gen_ai.usage.partial.input_tokens", None), ("gen_ai.agent.call.id", None),  # more words say something else
    ("gen_ai.usage.total_tokens", None), ("gen_ai.request.n", None), ("gen_ai.response.text", None), ("gen_ai.request.type", None),
])
def test_suggested_names(name, intended):
    [finding] = [f for f in lint_span(make_span("x", {name: 1}))[0] if f.code == "unknown-attribute"]
    assert finding.message == f"{name} is not in the conventions" and finding.level == ("warning" if intended else "info")
    assert (intended or "such as my_app.") in finding.fix


def test_replacements_exist_and_are_not_deprecated():
    registry = conventions()["attributes"]
    replaced = {k: v["deprecated"].get("replacement") for k, v in registry.items() if "deprecated" in v}
    assert replaced["gen_ai.usage.cache_creation.input_tokens"] == "gen_ai.usage.cache_write.input_tokens"
    for old, current in replaced.items():
        assert current is None or "deprecated" not in registry[current], old
        [note] = [f for f in lint_span(make_span("x", {"gen_ai.operation.name": "chat", old: 1}))[0] if f.code == "deprecated-attribute"]
        assert note.message == f"{old} is deprecated" and (current or "leave") in note.fix


def test_types_of_values():
    def wrong(key, value):
        return {m for code, m in found({key: value}) if code == "wrong-type"}

    reasons = "gen_ai.response.finish_reasons"
    assert wrong(reasons, ["stop"]) == wrong(reasons, []) == wrong(reasons, ("a", "b")) == set()
    assert wrong(reasons, "stop") == {f"{reasons} should be string[], found string"}
    assert wrong(reasons, [1]) == {f"{reasons} should be string[], found int[]"}
    assert wrong(reasons, ["a", 1]) == {f"{reasons} should be string[], found mixed[]"}
    assert wrong("gen_ai.request.temperature", 1) == set()
    assert wrong("gen_ai.request.max_tokens", 1.0) and wrong("gen_ai.request.stream", "true")
    assert wrong("gen_ai.response.model", {"a": 1}) == {"gen_ai.response.model should be string, found map"}
    assert wrong("gen_ai.operation.name", b"chat") == {"gen_ai.operation.name should be string, found bytes"}
    assert wrong("gen_ai.response.model", None) == set()  # an attribute without a value counts as missing
    missing = "gen_ai.response.model is recommended on gen_ai.client.inference spans"
    assert ("missing-recommended", missing) in found(chat(gen_ai__response__model=None))


def test_message_content_in_every_form():
    for key in ("gen_ai.input.messages", "gen_ai.prompt", "gen_ai.completion", "gen_ai.prompt.0.content",
                "gen_ai.retrieval.query.text", "gen_ai.memory.query.text", "gen_ai.tool.call.arguments"):
        assert "content-captured" in {f.code for f in lint_span(make_span("x", {key: "My card number is"}))[0]}, key
    assert "content-captured" not in {f.code for f in lint_span(make_span("x", {"gen_ai.prompt.0.role": "user"}))[0]}


def test_a_request_without_optional_settings_is_complete():
    """Nobody has to set a temperature, use a guardrail or get a fingerprint, so a span without them is not at fault."""
    bare = {k: v for k, v in GOOD_CHAT.items() if k not in ONLY_WHEN_GIVEN}
    assert len(bare) == len(GOOD_CHAT) - 7
    vectors = {**bare, "gen_ai.operation.name": "embeddings", "gen_ai.embeddings.dimension.count": 512}  # without formats
    assert found(vectors, "embeddings gpt-x") == set()
    documents = {"gen_ai.operation.name": "retrieval", "gen_ai.provider.name": "openai", "gen_ai.data_source.id": "d",
                 "server.address": "api.openai.com", "server.port": 443}  # without the number of documents
    assert found(documents, "retrieval d") == set()
    for provider in ("openai", "anthropic", "aws.bedrock", "x_ai"):
        attributes = {**bare, "gen_ai.provider.name": provider}
        assert found(attributes, "chat gpt-x") == set()
        assert lint([make_span("chat gpt-x", attributes)]).completeness == 100


def test_the_name_without_the_value_that_belongs_to_it():
    def name_for(attributes, name="x", **options):
        return [m for code, m in found(attributes, name, **options) if code == "span-name"]

    for operation, kind in (("chat", "client"), ("embeddings", "client"), ("create_agent", "client"), ("execute_tool", "internal"),
                            ("retrieval", "client"), ("plan", "internal")):
        assert name_for({"gen_ai.operation.name": operation}, kind=kind) == [f"span name should be {operation!r}"]
        assert name_for({"gen_ai.operation.name": operation}, operation, kind=kind) == []


@pytest.mark.parametrize(("more", "name", "fine"), [
    ({"gen_ai.skill.name": "pdf"}, "execute_tool t pdf", True), ({"gen_ai.skill.name": "pdf"}, "execute_tool t", True),
    ({"gen_ai.skill.name": "pdf", "gen_ai.skill.resource.name": "a.md"}, "execute_tool t pdf a.md", True),
    ({"gen_ai.skill.resource.name": "a.md"}, "execute_tool t a.md", True), ({"process.executable.name": "ls"}, "execute_tool t ls", True),
    ({}, "execute_tool t pdf", False), ({"gen_ai.skill.name": "pdf"}, "execute_tool t doc", False),
    ({"gen_ai.skill.name": "pdf"}, "execute_tool pdf", False)])
def test_names_of_tools_with_skills_and_programs(more, name, fine):
    tool = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "t", **more}
    assert ("span-name" not in {code for code, _ in found(tool, name, kind="internal")}) == fine


def test_the_status_and_the_error_type_agree():
    def codes(**options):
        attributes = options.pop("attributes", GOOD_CHAT)
        return {code for code, _ in found(attributes, "chat gpt-x", **options)}

    failed = {**GOOD_CHAT, "error.type": "timeout"}
    assert codes(error=True) == {"missing-error-type"} and codes(error=True, attributes=failed) == set()
    assert codes(attributes=failed) == {"status-not-error"} and codes(ok=True) == {"status-ok"}
    for attributes in ({"gen_ai.operation.name": "divine"}, {"gen_ai.request.model": "m"}):  # no rules, but the status counts
        assert "missing-error-type" in codes(attributes=attributes, error=True)
    assert codes(attributes={"http.request.method": "GET"}, error=True, ok=True) == set()
    statuses = [spans_from_otlp(trace([{"status": {"code": c}}]))[0] for c in (0, 1, 2, "STATUS_CODE_OK", "STATUS_CODE_ERROR", None)]
    assert [(s.ok, s.error) for s in statuses] == [(False, False), (True, False), (False, True), (True, False), (False, True), (False, False)]


def test_names_of_the_providers():
    for name in ("openai.agent.handoffs", "aws.bedrock.region", "mcp.tool", "a2a.agent"):
        [finding] = [f for f in lint_span(make_span("x", {name: 1}))[0] if f.code == "unknown-attribute"]
        assert finding.level == "info" and finding.attribute == name
    assert found({"openai.response.service_teir": "default"}) == {("unknown-attribute", "openai.response.service_teir is not in the conventions")}
    assert found({"aws.request_id": "1", "openai_model": "x"}) == set()


def test_every_finding_about_an_attribute_names_it():
    attributes = {"gen_ai.operation.name": "Chat", "gen_ai.system": "x", "gen_ai.usage.input_token": 1, "gen_ai.request.max_tokens": "5",
                  "gen_ai.input.messages": "x", "server.address": "a", "error.type": "x"}
    for finding in lint_span(make_span("chat", attributes, kind="server"))[0]:
        field = {"span-kind": "kind", "span-name": "name", "status-not-error": "status"}.get(finding.code)
        assert finding.attribute == (field or finding.message.split(" ")[0]), finding
    first = lint([make_span("x", attributes)]).to_dict()["findings"][0]
    assert first["attribute"] == "gen_ai.operation.name" and first["about"] == "wrong"


PART = {"type": "text", "content": "Hi"}


@pytest.mark.parametrize(("key", "value", "reason"), [
    ("gen_ai.input.messages", [{"role": "user", "parts": [PART, {"type": "image_url", "url": "x"}]}], None),
    ("gen_ai.input.messages", [{"role": "narrator", "name": None, "parts": []}], None),
    ("gen_ai.input.messages", ({"role": "user", "parts": (PART,)},), None),
    ("gen_ai.input.messages", [{"role": "user", "parts": [{"type": "blob", "modality": "smell", "content": None}]}], None),
    ("gen_ai.input.messages", [], None),
    ("gen_ai.input.messages", "Hi", "the text is not JSON"),
    ("gen_ai.input.messages", "[" * 100_000, "the text is not JSON"),
    ("gen_ai.retrieval.documents", '[{"id": "d", "score": NaN}]', "the text is not JSON"),
    ("gen_ai.system_instructions", r'[{"type": "text", "content": "\ud83d\ude00 \\ud800"}]', None),
    ("gen_ai.system_instructions", r'[{"type": "text", "content": "\ud83d"}]', "the text has half of a surrogate pair, which is no character"),
    ("gen_ai.input.messages", {"role": "user", "parts": [PART]}, "the value should be array, found object"),
    ("gen_ai.input.messages", ["Hi"], "[0] should be object, found string"),
    ("gen_ai.input.messages", [{"role": "user", "parts": [PART]}, {"role": "user", "content": "Hi"}], "[1].parts is missing"),
    ("gen_ai.input.messages", [{"role": 1, "parts": []}], "[0].role should be string, found number"),
    ("gen_ai.input.messages", [{"role": "user", "parts": ["Hi"]}], "[0].parts[0] should be object, found string"),
    ("gen_ai.input.messages", [{"role": "user", "parts": [{"text": "Hi"}]}], "[0].parts[0].type is missing"),
    ("gen_ai.input.messages", [{"role": "user", "parts": [{"type": "text", "text": "Hi"}]}], "[0].parts[0].content is missing"),
    ("gen_ai.input.messages", [{"role": "user", "parts": [{"type": 5}]}], "[0].parts[0].type should be string, found number"),
    ("gen_ai.input.messages", [{"role": "tool", "parts": [{"type": "tool_call_response", "id": "1"}]}], "[0].parts[0].response is missing"),
    ("gen_ai.input.messages", [{"role": "user", "name": 5, "parts": []}], "[0].name should be string or null, found number"),
    ("gen_ai.output.messages", [{"role": "assistant", "parts": [PART], "finish_reason": "stop"}], None),
    ("gen_ai.system_instructions", [PART], None),
    ("gen_ai.system_instructions", '"Be brief."', "the value should be array, found string"),
    ("gen_ai.tool.definitions", [{"type": "function", "name": "f", "parameters": {"type": "object"}}, {"type": "mcp", "name": "m"}], None),
    ("gen_ai.tool.definitions", [{"type": "function", "function": {"name": "f"}}], "[0].name is missing"),
    ("gen_ai.tool.definitions", [{"type": "function", "name": "f", "parameters": True}], "[0].parameters should be object or null, found boolean"),
    ("gen_ai.retrieval.documents", [{"id": "d", "score": 0.5}, {"id": "e", "score": 1}], None),
    ("gen_ai.retrieval.documents", [{"id": "d", "score": "high"}], "[0].score should be number or null, found string"),
    ("gen_ai.memory.records", [{"id": "m"}], "[0].content is missing"),
])
def test_recorded_content_follows_its_schema(key, value, reason):
    forms = [value] if isinstance(value, (str, tuple)) else [value, json.dumps(value)]
    for form in forms:
        told = [f for f in lint_span(make_span("x", {key: form}))[0] if f.code == "wrong-content"]
        assert [(f.level, f.message) for f in told] == ([("error", f"{key} does not follow its JSON schema: {reason}")] if reason else [])


def test_the_schemas_of_the_conventions_use_only_what_is_checked():
    known = {"type", "$ref", "anyOf", "properties", "required", "additionalProperties", "const", "enum", "items", "$defs", "not"}

    def words(schema, names=False):
        for key, value in schema.items():
            yield from () if names else (key,)
            if key == "additionalProperties":
                assert value is True
            for part in value if isinstance(value, list) else [value]:
                if isinstance(part, dict):
                    yield from words(part, key in ("properties", "$defs"))

    for schema in conventions()["content"].values():
        assert set(words(schema)) <= known


# Traces --------------------------------------------------------------------------------------

def tree(*rows):
    """Spans from (id, parent, operation) with "trace/" before an id for another trace."""
    out = []
    for own, parent, operation in rows:
        trace_id, _, span_id = own.rpartition("/")
        attributes = {"gen_ai.operation.name": operation} if operation else {}
        out.append(Span(own, "internal", attributes, {}, span_id, parent, trace_id, resource={"service.name": "s"}))
    return {code: {f.span for f in lint(out).findings if f.code == code} for code in ("orphan-span", "tool-outside-agent")}


def test_tools_outside_agents():
    tool = "execute_tool"
    assert tree(("a", "", tool))["tool-outside-agent"] == {"a"}
    assert tree(("a", "", None), ("b", "a", None), ("c", "b", tool), ("d", "c", tool))["tool-outside-agent"] == {"c", "d"}
    assert tree(("a", "", "invoke_agent"), ("b", "a", None), ("c", "b", tool), ("d", "", "chat"), ("e", "d", tool)) == {
        "orphan-span": set(), "tool-outside-agent": set()}
    assert tree(("b", "gone", None), ("c", "b", tool)) == {"orphan-span": {"b"}, "tool-outside-agent": set()}
    assert tree(("a", "b", tool), ("b", "a", tool)) == {"orphan-span": set(), "tool-outside-agent": set()}


def test_span_ids_belong_to_their_trace():
    assert tree(("t1/1", "", None), ("t2/2", "1", None))["orphan-span"] == {"t2/2"}
    assert tree(("T1/AB", "", "chat"), ("t1/c", "ab", "execute_tool")) == {"orphan-span": set(), "tool-outside-agent": set()}


def test_a_very_deep_trace():
    rows = [("0", "", None)] + [(str(i), str(i - 1), "execute_tool") for i in range(1, 5000)]
    started = time.perf_counter()
    assert len(tree(*rows)["tool-outside-agent"]) == 4999
    assert time.perf_counter() - started < 10


def test_names_from_a_trace_are_printed_on_one_line(tmp_path, capsys):
    path = save(tmp_path, json.dumps(trace([span("a|b\n\x1b[2J<i>\ud800", "1", None, 3, {"gen_ai.system": "openai"})])))
    assert main(["check", str(path)]) == 1
    out = capsys.readouterr().out
    assert "\x1b" not in out and '[a|b [2J<i> ] gen_ai.system is deprecated\n    fix: record gen_ai.provider.name = "openai"' in out
    assert main(["check", str(path), "--markdown"]) == 1
    rows = capsys.readouterr().out.partition("\n|---|---|---|---|---|---|\n")[2].splitlines()
    assert rows and all(row.replace("\\|", "").count("|") == 7 for row in rows) and "&lt;i>" in rows[0]


def test_strict_and_info(tmp_path, capsys):
    path = save(tmp_path, json.dumps(trace([span("other", "1", None, 3, {**GOOD_CHAT, "gen_ai.input.messages": MESSAGES})])))
    assert main(["check", str(path), "--show-info"]) == 0
    assert "content-captured" in capsys.readouterr().out
    assert main(["check", str(path), "--strict"]) == 1
    assert "content-captured" not in capsys.readouterr().out


def test_one_thing_is_told_as_one():
    report = Report(spans=3, genai_spans=1, findings=[], completeness=91.6, correctness=92.8, asked=12, missing=1, values=14, wrong=1, by_type={}, version="v1")
    assert report.scores()[0].endswith("1 of the 12 attributes that the conventions ask for is missing")
    assert report.scores()[1].endswith("1 of the 14 recorded values is wrong") and "(1 GenAI span of 3; 0 errors, 0 warnings;" in report.to_markdown()
