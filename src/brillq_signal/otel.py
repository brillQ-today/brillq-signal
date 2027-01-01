"""Checks the spans of a running program: for everything that records its work with the OpenTelemetry SDK for Python."""

from __future__ import annotations

import logging
import threading
import traceback
from collections import deque
from collections.abc import Callable, Sequence

try:
    from opentelemetry.sdk.trace import ReadableSpan, SpanProcessor
    from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult
except ImportError:
    raise ImportError('brillq_signal.otel needs the OpenTelemetry SDK: pip install "brillq-signal[otel]"') from None

from .lint import Report, lint, lint_span
from .rules import Conventions
from .spans import Finding, Span, span_of

__all__ = ["Checker"]

_KEPT = 10_000  # spans for report(), so that a long run does not fill the memory
_TOLD = 1_000  # different findings in the log; a name with a number in it could make any number of them


class Checker(SpanProcessor, SpanExporter):
    """Checks the spans of a tracer provider, each one when it ends.

    In a test, add it to the provider, run the agent and look at ``report()``:

        provider.add_span_processor(checker := Checker())
        ...
        assert checker.report().errors == []

    In production, give it a logger or a function of your own, and let the SDK run it in the background:

        provider.add_span_processor(BatchSpanProcessor(Checker(log=logging.getLogger("telemetry"), sample=0.05)))

    ``log`` gets every kind of finding once, on one line and without what people and models said. ``on_finding`` gets
    every finding. With one of them no span is kept, and what only a whole trace tells is not checked. ``sample`` is the
    share of the traces that are checked. An error in here or in ``on_finding`` goes to the log and never into the program."""

    def __init__(self, on_finding: Callable[[Finding], object] | None = None, *, log: logging.Logger | None = None, sample: float = 1.0,
                 against: Conventions | None = None) -> None:
        if not 0 <= sample <= 1:
            raise ValueError("sample is the share of the traces to check, from 0 to 1")
        self._on_finding, self._log = on_finding, log
        self._against = against
        self._limit = round(sample * 2**64)
        self._spans: deque[Span] = deque(maxlen=0 if on_finding or log else _KEPT)
        self._told: set[tuple[str, ...]] = set()
        self._lock = threading.Lock()

    def on_end(self, span: ReadableSpan) -> None:
        """Called by the SDK when a span ends."""
        self.export([span])

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        """Called by a processor that hands on the spans of some time at once, such as BatchSpanProcessor."""
        for span in spans:
            try:
                self._check(span)
            except Exception as error:  # telemetry must not stop the program that it is about
                at = traceback.extract_tb(error.__traceback__)[-1]
                self._say(self._log, logging.WARNING, f"a span was not checked: {type(error).__name__} in {at.filename}, line {at.lineno}", at.filename, str(at.lineno))
        return SpanExportResult.SUCCESS

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        """Nothing waits in here. Without this answer older versions of the SDK do not flush the processors behind this one."""
        return True

    def _check(self, recorded: ReadableSpan) -> None:
        context = recorded.get_span_context()
        if context is None or context.trace_id % 2**64 >= self._limit:  # the sampler of the SDK looks at the same digits
            return
        span = _read(recorded)
        if not (self._on_finding or self._log):
            with self._lock:
                full = len(self._spans) == _KEPT
                self._spans.append(span)
            if full:
                self._say(None, logging.WARNING, f"report() only looks at the last {_KEPT:,} spans; clear() between two tests forgets them", "full")
            return
        findings, tally = lint_span(span, self._against)
        for finding in findings:
            if self._log:
                said = "; ".join(line.strip() for line in str(finding).splitlines())
                self._say(self._log, logging.INFO if finding.level == "info" else logging.WARNING, said, finding.code, finding.attribute, tally.type or "")
            if self._on_finding:
                self._on_finding(finding)

    def _say(self, log: logging.Logger | None, level: int, said: str, *kind: str) -> None:
        """One line for each kind."""
        with self._lock:
            if kind in self._told or len(self._told) >= _TOLD:
                return
            self._told.add(kind)
        (log or logging.getLogger(__name__)).log(level, "%s", said)

    @property
    def spans(self) -> list[Span]:
        """The spans that were kept, in the order in which they ended."""
        with self._lock:
            return list(self._spans)

    def report(self) -> Report:
        """The findings and scores for the spans that were kept."""
        return lint(self.spans, self._against)

    def clear(self) -> None:
        """Forget the spans, for the next test with the same provider."""
        with self._lock:
            self._spans.clear()


def _read(span: ReadableSpan) -> Span:
    """A span of the SDK as Signal looks at it."""
    context, parent, scope, status = span.get_span_context(), span.parent, span.instrumentation_scope, span.status.status_code.name
    return span_of(
        span.name, span.kind.name.lower(), dict(span.attributes or {}), span_id=f"{context.span_id:016x}" if context else "",
        parent_id=f"{parent.span_id:016x}" if parent else "", trace_id=f"{context.trace_id:032x}" if context else "", error=status == "ERROR", ok=status == "OK",
        resource=dict(span.resource.attributes), start=span.start_time or 0, end=span.end_time or 0, schema_url=(scope and scope.schema_url) or "",
        dropped=span.dropped_attributes)
