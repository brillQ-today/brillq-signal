"""The built-in tour: a trace of a support agent with the usual gaps, the same trace with nothing missing and the wrong
types, and the same trace as it should be."""

from __future__ import annotations

import json
from typing import Any

from . import __version__
from ._console import (
    bad,
    bar,
    heading,
    ok,
    paint,
    save_report,
    say,
    table,
    title,
    try_it,
    verdict,
    warn,
    welcome,
)
from .lint import Report, lint
from .otlp import spans_from_otlp

NAME = "brillQ Signal"
TAGLINE = "Can your agent traces say what a run cost and why it failed?"
COMMANDS = [
    ("brillq-signal demo", "a short tour on built-in sample data, no setup needed"),
    ("brillq-signal check traces.json", "check exported traces (OTLP JSON)"),
    ("brillq-signal check traces/*.json --strict --min-completeness 80", "the same as a gate in CI"),
    ("brillq-signal conventions", "span types and name templates of the conventions"),
    ("brillq-signal --help", "every command and option"),
]
AGENT_TOTALS = {"gen_ai.usage.input_tokens": 4280, "gen_ai.usage.output_tokens": 420, "gen_ai.request.max_tokens": 1024,
                "gen_ai.request.temperature": 0, "gen_ai.request.top_p": 1, "gen_ai.request.stop_sequences": ["END"],
                "gen_ai.response.finish_reasons": ["stop"]}
TRACE = "5b8efff798038103d269b633813fc60c"


def _attribute(key: str, value: Any) -> dict[str, Any]:
    if isinstance(value, int):
        return {"key": key, "value": {"intValue": str(value)}}
    if isinstance(value, list):
        return {"key": key, "value": {"arrayValue": {"values": [{"stringValue": v} for v in value]}}}
    return {"key": key, "value": {"stringValue": value}}


def _span(number: int, name: str, kind: int, attributes: dict[str, Any], parent: bool = True, failed: bool = False) -> dict[str, Any]:
    span = {"traceId": TRACE, "spanId": f"eee19b7ec3c1b17{number}", "name": name, "kind": kind,
            "startTimeUnixNano": str(1765876800000000000 + number * 10**9),
            "endTimeUnixNano": str(1765876800000000000 + (number + 1) * 10**9),
            "attributes": [_attribute(k, v) for k, v in attributes.items()],
            "status": {"code": 2, "message": "timeout"} if failed else {}}
    if parent:
        span["parentSpanId"] = "eee19b7ec3c1b170"
    return span


def sample_trace(state: str) -> dict[str, Any]:
    """One support ticket: a model call, a failed tool call, a second model call. "recorded" has the usual gaps, "right"
    has everything as it should be, and "text" has everything too, from an exporter that writes each value as text."""
    model = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "model-x"}
    usage = {"gen_ai.usage.input_tokens": 2140, "gen_ai.usage.output_tokens": 210, "gen_ai.response.model": "model-x",
             "gen_ai.response.finish_reasons": ["stop"], "gen_ai.response.id": "resp_01", "server.address": "api.example.com",
             "server.port": 443, "gen_ai.request.max_tokens": 1024, "gen_ai.request.temperature": 0,
             "gen_ai.request.top_p": 1, "openai.api.type": "responses", "openai.response.system_fingerprint": "fp_01"}
    tool = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "lookup_order"}
    if state == "recorded":
        return _request([], [
            _span(0, "handle_ticket", 1, {"ticket.id": "T-4471"}, parent=False),
            _span(1, "llm_call", 3, {**model, "gen_ai.system": "OpenAI"}),
            _span(2, "execute_tool lookup_order", 1, tool, failed=True),
            _span(3, "chat model-x", 3, {**model, "gen_ai.provider.name": "openai", "gen_ai.usage.input_tokens": 2140,
                                         "gen_ai.usage.output_tokens": 210,
                                         "gen_ai.input.messages": '[{"role": "user", "parts": [{"type": "text", "content": "My card number is ..."}]}]'}),
        ])
    agent: dict[str, Any] = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "support", "gen_ai.conversation.id": "T-4471", **AGENT_TOTALS}
    call: dict[str, Any] = {**model, "gen_ai.provider.name": "openai", **usage}
    lookup = {**tool, "error.type": "timeout", "gen_ai.tool.call.id": "call_1", "gen_ai.agent.name": "support"}
    if state == "text":
        agent, call = ({key: value if isinstance(value, str) else json.dumps(value) for key, value in each.items()} for each in (agent, call))
    return _request([_attribute("service.name", "support-agent")], [
        _span(0, "invoke_agent support", 1, agent, parent=False), _span(1, "chat model-x", 3, call),
        _span(2, "execute_tool lookup_order", 1, lookup, failed=True), _span(3, "chat model-x", 3, call)])


def _request(resource: list[dict[str, Any]], spans: list[dict[str, Any]]) -> dict[str, Any]:
    return {"resourceSpans": [{"resource": {"attributes": resource}, "scopeSpans": [{"scope": {"name": "support-agent"}, "spans": spans}]}]}


def intro() -> int:
    return welcome(NAME, __version__, TAGLINE, COMMANDS)


def _scores(report: Report) -> None:
    table([(name, bar(score), paint(f"{score:g}/100", "bold"), words) for name, score, words in (
        ("complete", report.completeness, f"{report.asked - report.missing} of {report.asked} attributes are there"),
        ("correct", report.correctness, f"{report.values - report.wrong} of {report.values} values are right"))])


def run(report: str | None = None) -> int:
    title(NAME, TAGLINE, "demo")
    say("A support agent is instrumented with OpenTelemetry. The traces arrive in the backend,")
    say("yet the dashboard cannot show the cost of a ticket, and failed tool calls are invisible.")
    spans = spans_from_otlp(sample_trace("recorded"))
    before, text, after = lint(spans), *(lint(spans_from_otlp(sample_trace(state))) for state in ("text", "right"))

    heading("The trace as recorded")
    _scores(before)
    codes = {finding.code for finding in before.findings}
    problems = [
        ("missing-required", bad, "llm_call: no gen_ai.provider.name, so the call belongs to no provider"),
        ("missing-recommended", bad, "llm_call: no token usage, so the cost of this ticket cannot be computed"),
        ("missing-error-type", bad, "execute_tool lookup_order: failed, but no error.type; the error view stays empty"),
        ("missing-service-name", warn, "no service.name on the resource, so the spans belong to no service"),
        ("deprecated-attribute", warn, "llm_call: gen_ai.system is deprecated; backends group by gen_ai.provider.name"),
        ("span-name", warn, "llm_call: named freely; the convention is 'chat model-x'"),
        ("content-captured", warn, "chat model-x: the user's message is recorded in the trace, card number and all"),
    ]
    for show, words in [(show, words) for code, show, words in problems if code in codes]:
        show(words)
    say(paint(f"  {len(before.errors)} errors and {len(before.warnings)} warnings in 4 spans; `brillq-signal check` lists each one and what to do, first of all:", "dim"))
    say(f"    {before.errors[0].fix}")

    heading("Nothing is missing, but an exporter writes every value as text")
    _scores(text)
    bad("gen_ai.usage.input_tokens is text, and as text 2140 and 2140 make 21402140: no cost report can use it")
    bad("gen_ai.response.finish_reasons is one text instead of a list, so nobody can count the answers that were cut off")
    say(paint(f"  {len(text.errors)} errors. Complete is not correct, so the two are never mixed into one score.", "dim"))

    heading("After fixing what the report names")
    _scores(after)
    ok(f"{len(after.errors)} errors; token usage and error types on every span; no message content recorded")

    verdict("Complete and correct: this trace can answer what the ticket cost and what failed.")
    say(paint("All three traces were checked against the OpenTelemetry GenAI semantic conventions that come with the tool.", "dim"))
    if report:
        from . import visual

        save_report(report, visual.draw(before, spans), visual.html(before, spans))
    try_it("brillq-signal check your-traces.json", "brillq-signal check traces/*.json --strict --min-completeness 80")
    return 0
