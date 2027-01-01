"""Spans from files: OTLP JSON, and what the console exporter of the Python SDK prints."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .otlp import json_object, spans_from_otlp
from .spans import Span, span_of

REQUESTS = {"resourceSpans", "resource_spans", "resourceLogs", "resource_logs", "resourceMetrics", "resource_metrics"}


def _documents(text: str) -> Iterator[Any]:
    """The JSON values in a text, one after another: a single one, JSON Lines, or indented ones in a row."""
    decoder = json.JSONDecoder(object_pairs_hook=json_object)
    start = re.compile(r"[^ \t\r\n]")
    at = 0
    while found := start.search(text, at):
        value, at = decoder.raw_decode(text, found.start())
        yield value


def _nanoseconds(text: Any) -> int:
    """A time such as 2026-01-01T00:00:00.000000Z, or 0 for a span without one."""
    if text is None:
        return 0
    moment = datetime.strptime(str(text), "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)
    return (moment - datetime(1970, 1, 1, tzinfo=timezone.utc)) // timedelta(microseconds=1) * 1000


def _printed(data: dict[str, Any]) -> Span:
    """A span as ConsoleSpanExporter prints it: plain values, ids with 0x and times as text."""
    context, status, resource = (data.get(name) or {} for name in ("context", "status", "resource"))
    trace_id, span_id, parent_id = (str(text or "").removeprefix("0x") for text in (context.get("trace_id"), context.get("span_id"), data["parent_id"]))
    return span_of(
        str(data["name"]), str(data["kind"]).lower().removeprefix("spankind."), data.get("attributes") or {}, span_id=span_id, parent_id=parent_id,
        trace_id=trace_id, error=status.get("status_code") == "ERROR", ok=status.get("status_code") == "OK",
        resource=resource.get("attributes") or {}, start=_nanoseconds(data.get("start_time")), end=_nanoseconds(data.get("end_time")))


def load_spans(path: str | Path) -> list[Span]:
    """Spans from a file: an OTLP export request in JSON, a list of them, several in a row (JSON Lines), or what the
    console exporter of the Python SDK prints. Requests with logs or metrics are passed over. ValueError says that the
    file holds no spans, or why it cannot be read."""
    data = Path(path).read_bytes()
    spans: list[Span] = []
    found = False
    try:
        for document in _documents(data.decode(json.detect_encoding(data))):
            for part in document if isinstance(document, list) else [document]:
                if isinstance(part, dict) and REQUESTS & part.keys():
                    found = True
                    spans.extend(spans_from_otlp(part))
                elif isinstance(part, dict) and {"name", "context", "kind", "parent_id"} <= part.keys():
                    found = True
                    spans.append(_printed(part))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} is not valid JSON ({error.msg} at line {error.lineno}, column {error.colno})") from None
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text") from None
    except RecursionError:
        raise ValueError(f"{path} is nested too deeply") from None
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from None
    if not found:
        raise ValueError(f"{path} holds no OTLP traces (no resourceSpans)")
    return spans
