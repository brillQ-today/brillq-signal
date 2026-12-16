"""brillQ Signal: check AI agent telemetry against the OpenTelemetry GenAI semantic conventions."""

from __future__ import annotations

__version__ = "0.1.0"

from .lint import (
    Finding,
    Report,
    Span,
    conventions,
    lint,
    lint_span,
    load_spans,
    make_span,
    span_type,
    spans_from_otlp,
)

__all__ = [
    "Finding",
    "Report",
    "Span",
    "__version__",
    "conventions",
    "lint",
    "lint_span",
    "load_spans",
    "make_span",
    "span_type",
    "spans_from_otlp",
]
