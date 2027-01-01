"""The checker inside of a running program: spans of the OpenTelemetry SDK, in a test and in production."""

import logging
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("opentelemetry.sdk.trace")
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, SpanLimits, SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    ConsoleSpanExporter,
    SimpleSpanProcessor,
)
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.sdk.trace.sampling import TraceIdRatioBased
from opentelemetry.trace import SpanContext, SpanKind, StatusCode
from test_signal import GOOD_CHAT

from brillq_signal import Conventions, conventions, lint_span, load_spans, otel
from brillq_signal.otel import Checker

SECRET = "my card number is 4111"
AGENT = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "support", "gen_ai.usage.input_tokens": 120, "gen_ai.usage.output_tokens": 30,
         "gen_ai.response.finish_reasons": ["stop"]}
TOOL = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "search"}


def tracer(*processors, **options):
    provider = TracerProvider(resource=Resource.create({"service.name": "support"}), **options)
    for processor in processors:
        provider.add_span_processor(processor)
    return provider.get_tracer("bot")


def record(bot, name="chat gpt-x", kind=SpanKind.CLIENT, status=None, attributes=None):
    with bot.start_as_current_span(name, kind=kind, attributes={**GOOD_CHAT, **(attributes or {})}) as span:
        if status:
            span.set_status(status)


@pytest.fixture
def told(caplog):
    """The lines in the log, with their level."""
    caplog.set_level(logging.INFO)
    return lambda: [(line.levelname, line.getMessage()) for line in caplog.records]


def test_in_a_test():
    checker = Checker()
    bot = tracer(checker)
    with bot.start_as_current_span("invoke_agent support", attributes=AGENT):
        record(bot)
        with bot.start_as_current_span("execute_tool search", attributes=TOOL):
            pass
    report = checker.report()
    assert report.errors == [] and report.findings == [] and report.genai_spans == 3
    assert (report.completeness, report.correctness) == (100, 100)
    assert [span.name for span in checker.spans] == ["chat gpt-x", "execute_tool search", "invoke_agent support"]
    chat, _, agent = checker.spans
    assert (chat.parent_id, chat.trace_id) == (agent.span_id, agent.trace_id) and len(chat.span_id) == 16 and len(chat.trace_id) == 32
    assert 0 < agent.start <= chat.start <= chat.end <= agent.end

    record(bot, attributes={"gen_ai.usage.input_tokens": 17.7, "gen_ai.usage.output_tokens": True})
    assert [(f.code, f.attribute) for f in checker.report().errors] == [("wrong-type", "gen_ai.usage.input_tokens"), ("wrong-type", "gen_ai.usage.output_tokens")]
    with bot.start_as_current_span("execute_tool search", attributes=TOOL):
        pass
    assert "tool-outside-agent" in {f.code for f in checker.report().findings}  # only the whole trace tells
    checker.clear()
    assert checker.spans == [] and checker.report().findings == []


def test_kinds_statuses_and_types_of_the_sdk():
    checker = Checker()
    bot = tracer(checker)
    for kind in SpanKind:
        record(bot, kind=kind)
    for status in StatusCode:
        record(bot, status=status)
    assert [span.kind for span in checker.spans[:5]] == ["internal", "server", "client", "producer", "consumer"]
    assert [(span.ok, span.error) for span in checker.spans[5:]] == [(False, False), (True, False), (False, True)]
    checker.clear()
    values = {"text": "a", "yes": True, "whole": 1, "share": 0.5, "texts": ("a", "b"), "numbers": [1, 2], "none": []}
    record(bot, attributes=values)
    assert {key: checker.spans[0].types[key] for key in values} == {
        "text": "string", "yes": "boolean", "whole": "int", "share": "double", "texts": "string[]", "numbers": "int[]", "none": "array"}


def test_the_console_exporter_says_the_same(tmp_path):
    """Both ways to a span of the SDK, as an object and as what ConsoleSpanExporter prints, lead to the same findings."""
    checker, file = Checker(), tmp_path / "spans.json"
    with file.open("w", encoding="utf-8") as out:
        bot = tracer(checker, SimpleSpanProcessor(ConsoleSpanExporter(out=out)))
        for attributes in ({}, {"gen_ai.usage.input_tokens": 17.7}, {"gen_ai.system": "openai"}, {"gen_ai.response.finish_reasons": "stop"}):
            record(bot, attributes=attributes)
        with bot.start_as_current_span("invoke_agent support", attributes=AGENT):
            record(bot, "llm", SpanKind.INTERNAL, StatusCode.ERROR)
    printed = load_spans(file)
    assert len(printed) == 6 and [(s.name, s.kind, s.types, s.span_id, s.parent_id, s.trace_id, s.error) for s in printed] == [
        (s.name, s.kind, s.types, s.span_id, s.parent_id, s.trace_id, s.error) for s in checker.spans]
    assert [lint_span(s)[0] for s in printed] == [lint_span(s)[0] for s in checker.spans]


def test_in_production_the_log_gets_each_kind_of_finding_once(told):
    checker = Checker(log=logging.getLogger("telemetry"))
    bot = tracer(checker)
    said = {"gen_ai.input.messages": f'[{{"role": "user", "parts": [{{"type": "text", "content": "{SECRET}"}}]}}]',
            "gen_ai.output.messages": SECRET, "gen_ai.prompt": SECRET, "gen_ai.prompt.0.content": SECRET, "gen_ai.system_instructions": [SECRET],
            "gen_ai.tool.call.arguments": f'{{"card": "{SECRET}"}}', "gen_ai.response.finish_reasons": SECRET, "gen_ai.usage.input_tokens": SECRET}
    for _ in range(3):
        record(bot, attributes=said, status=StatusCode.ERROR)
    lines = told()
    assert len(lines) == len(set(lines)) > 8 and SECRET not in str(lines)
    assert ("WARNING", "WARNING deprecated-attribute: [chat gpt-x] gen_ai.prompt is deprecated; fix: record the messages in gen_ai.input.messages as "
            '[{"role": "user", "parts": [{"type": "text", "content": "..."}]}], or leave them out') in lines
    assert any(level == "WARNING" and said.startswith("ERROR   missing-error-type: [chat gpt-x]") and "; fix: " in said for level, said in lines)
    assert any(level == "INFO" and "content-captured" in said for level, said in lines)
    assert all("\n" not in said for _, said in lines)
    assert checker.spans == []  # nothing is kept
    with bot.start_as_current_span("execute_tool search", attributes={**TOOL, "gen_ai.prompt": SECRET}):
        pass
    assert len(told()) > len(lines)  # the same on another type of span is another kind


def test_the_log_stays_short_when_names_hold_numbers(told, monkeypatch):
    monkeypatch.setattr(otel, "_TOLD", 20)
    bot = tracer(Checker(log=logging.getLogger("telemetry")))
    for number in range(50):
        record(bot, attributes={f"gen_ai.prompt.{number}.content": SECRET})
    assert len(told()) == 20


def test_a_function_gets_every_finding():
    found = []
    bot = tracer(Checker(found.append))
    for _ in range(3):
        record(bot, attributes={"gen_ai.system": "openai"})
    assert [(f.code, f.fix) for f in found] == [("deprecated-attribute", "leave it out, gen_ai.provider.name is there")] * 3
    assert len({f.span_id for f in found}) == 3


def test_an_error_never_reaches_the_program(told, monkeypatch):
    def refuse(finding):
        raise KeyError(SECRET)

    bot = tracer(Checker(refuse))
    for _ in range(3):
        record(bot, attributes={"gen_ai.system": "openai"})
    [(level, said)] = told()
    assert level == "WARNING" and said.startswith("a span was not checked: KeyError in ") and "test_otel.py, line " in said
    monkeypatch.setattr(otel, "_read", refuse)
    checker = Checker()
    record(tracer(checker))
    assert checker.spans == [] and len(told()) == 2


def test_a_share_of_the_traces():
    """The same traces as with the sampler of the SDK, and all spans of each."""
    some, every = Checker(sample=0.25), Checker()
    bot = tracer(some, every)
    for _ in range(200):
        with bot.start_as_current_span("invoke_agent support", attributes=AGENT):
            record(bot)
    limit = TraceIdRatioBased.get_bound_for_rate(0.25)
    assert [s.span_id for s in some.spans] == [s.span_id for s in every.spans if int(s.trace_id, 16) % 2**64 < limit]
    assert 0 < len(some.spans) < len(every.spans) == 400 and len(some.spans) % 2 == 0
    nothing = Checker(sample=0)
    record(tracer(nothing))
    assert nothing.spans == []
    for percent in (5, -0.1):
        with pytest.raises(ValueError, match="from 0 to 1"):
            Checker(sample=percent)


def test_in_the_background():
    found = []
    provider = TracerProvider()
    provider.add_span_processor(BatchSpanProcessor(Checker(found.append)))
    record(provider.get_tracer("bot"), attributes={"gen_ai.usage.input_tokens": True})
    assert provider.force_flush() and [f.code for f in found] == ["wrong-type"]
    provider.shutdown()


def test_the_processors_behind_it_are_flushed(monkeypatch):
    """In older versions of the SDK the class that every processor comes from gives no answer, and the provider takes that for a failure and stops."""
    monkeypatch.setattr(SpanProcessor, "force_flush", lambda self, timeout_millis=0: None)
    checker, sent = Checker(), InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(checker)
    provider.add_span_processor(BatchSpanProcessor(sent))
    record(provider.get_tracer("bot"))
    assert checker.force_flush() is True and provider.force_flush() and len(sent.get_finished_spans()) == 1
    provider.shutdown()


def test_the_lines_in_the_readme(told):
    """Those for a test and those for production, with a provider and an agent."""
    readme = (Path(__file__).resolve().parent.parent / "README.md").read_text(encoding="utf-8")
    in_a_test, in_production = (next(lines for lines in re.findall(r"(?s)```python\n(.*?)```", readme) if word in lines) for word in ("run_the_agent()", "BatchSpanProcessor"))
    provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
    names = {"provider": provider, "run_the_agent": lambda: record(provider.get_tracer("bot"))}
    exec(in_a_test, names)
    assert len(names["checker"].spans) == 1 and "sample=0.05" in in_production
    exec(in_production.replace("sample=0.05", "sample=1"), names)
    record(provider.get_tracer("bot"), attributes={"gen_ai.system": "openai"})
    assert provider.force_flush() and "gen_ai.system is deprecated" in str(told())


def test_a_long_run_does_not_fill_the_memory(told, monkeypatch):
    monkeypatch.setattr(otel, "_KEPT", 5)
    checker = Checker()
    bot = tracer(checker)
    for number in range(5):
        record(bot, str(number))
    assert told() == []
    record(bot, "5")
    record(bot, "6")
    assert [span.name for span in checker.spans] == ["2", "3", "4", "5", "6"]
    assert told() == [("WARNING", "report() only looks at the last 5 spans; clear() between two tests forgets them")]


def test_another_version_and_what_else_a_span_tells():
    other = Conventions({**conventions(), "version": "v0.0.1"})
    checker = Checker(against=other)
    provider = TracerProvider(span_limits=SpanLimits(max_span_attributes=3))
    provider.add_span_processor(checker)
    record(provider.get_tracer("bot", schema_url="https://opentelemetry.io/schemas/1.40.0"))
    report = checker.report()
    assert report.version == "v0.0.1" and "missing-service-name" in {f.code for f in report.findings}  # the SDK writes unknown_service
    [span] = checker.spans
    assert span.schema_url == "https://opentelemetry.io/schemas/1.40.0" and span.dropped == len(GOOD_CHAT) - 3
    assert "dropped-attributes" in {f.code for f in report.findings}


def test_a_span_without_a_context_or_without_times():
    """The SDK makes none, and its class allows them."""
    checker = Checker()
    checker.export([ReadableSpan("lost"), ReadableSpan("bare", context=SpanContext(1, 2, is_remote=False))])
    assert [(span.name, span.start, span.end, span.attributes, span.schema_url) for span in checker.spans] == [("bare", 0, 0, {}, "")]


def test_without_the_sdk():
    code = "import sys; sys.modules['opentelemetry.sdk.trace'] = None; import brillq_signal; import brillq_signal.otel"
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    assert done.returncode == 1 and done.stderr.strip().endswith('ImportError: brillq_signal.otel needs the OpenTelemetry SDK: pip install "brillq-signal[otel]"')
