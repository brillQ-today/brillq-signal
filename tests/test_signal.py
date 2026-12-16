import json

from brillq_signal import conventions, lint, lint_span, load_spans, make_span, span_type
from brillq_signal.cli import main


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


def span(name, span_id, parent, kind, attrs, error=False):
    out = {"traceId": "t1", "spanId": span_id, "name": name, "kind": kind,
           "startTimeUnixNano": "1", "endTimeUnixNano": "2", "attributes": [attr(k, v) for k, v in attrs.items()]}
    if parent:
        out["parentSpanId"] = parent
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
    findings, counts = lint_span(make_span("chat gpt-x", GOOD_CHAT))
    assert [f for f in findings if f.level in ("error", "warning")] == []
    assert counts["required"] == counts["required_present"]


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
    messages = " ".join(f.message for f in findings)
    assert "use gen_ai.provider.name" in messages and "did you mean gen_ai.usage.input_tokens" in messages


def test_enum_case_and_span_kind():
    attrs = dict(GOOD_CHAT, **{"gen_ai.provider.name": "OpenAI"})
    findings, _ = lint_span(make_span("chat gpt-x", attrs, kind="server"))
    codes = {f.code for f in findings}
    assert "enum-case" in codes and "span-kind" in codes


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
    assert 0 < report.coverage <= 100
    assert "| error | missing-error-type | 1 |" in report.to_markdown()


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
    assert "coverage 100/100" in capsys.readouterr().out
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(trace([span("llm", "c1", None, 3, {"gen_ai.operation.name": "chat"})])), encoding="utf-8")
    assert main(["check", str(bad)]) == 1
    assert main(["check", str(good), "--min-coverage", "101"]) == 1
    capsys.readouterr()
    assert main(["check", str(bad), "--json"]) == 1
    data = json.loads(capsys.readouterr().out)
    assert data["errors"] >= 1 and data["conventions"] == "v0.1.0"
    assert main(["conventions"]) == 0
    assert "gen_ai.client.inference" in capsys.readouterr().out
