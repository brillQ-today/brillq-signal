"""brillQ Signal: check AI agent telemetry against the OpenTelemetry GenAI semantic conventions."""

from __future__ import annotations

__version__ = "0.1.0"

from .files import load_spans
from .lint import Report, Tally, lint, lint_span, span_type
from .otlp import spans_from_otlp
from .rules import Conventions, conventions
from .spans import Finding, Span, make_span

__all__ = [
    "Conventions",
    "Finding",
    "Report",
    "Span",
    "Tally",
    "__version__",
    "conventions",
    "lint",
    "lint_span",
    "load_spans",
    "make_span",
    "span_type",
    "spans_from_otlp",
]
