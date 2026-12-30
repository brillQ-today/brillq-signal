"""A pytest plugin that writes down every span a test suite hands to its exporter in memory. record.py uses it.

It keeps the attributes that the conventions for GenAI are about and drops the rest, such as the paths of source files,
the names of machines and the texts of errors.
"""

from __future__ import annotations

import base64
import contextlib
import json
import os
import threading
from collections.abc import Iterable, Mapping
from typing import Any

from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

GENAI = ("gen_ai.", "mcp.", "a2a.", "openai.", "aws.bedrock.")
KEPT = (*GENAI, "server.", "client.", "network.", "http.", "rpc.", "jsonrpc.", "error.type", "process.executable.name")

_lock = threading.Lock()
_rows: list[str] = []  # written at the end: some suites forbid blocking calls, such as writing a file, during a test
_test = ""


def _value(value: Any) -> dict[str, Any]:
    """The value as OTLP writes it."""
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, bytes):
        return {"bytesValue": base64.b64encode(value).decode()}
    if isinstance(value, (list, tuple)):
        return {"arrayValue": {"values": [_value(item) for item in value]}}
    if isinstance(value, Mapping):
        return {"kvlistValue": {"values": [{"key": str(key), "value": _value(item)} for key, item in value.items()]}}
    return {} if value is None else {"stringValue": str(value)}


def _write(spans: Iterable[Any]) -> None:
    for span in spans:
        attributes = dict(span.attributes or {})
        # Logfire announces a span with a copy of it when it starts. Its real span follows with all attributes.
        if not any(key.startswith(GENAI) for key in attributes) or attributes.get("logfire.span_type") == "pending_span":
            continue
        row = {"test": _test, "name": span.name, "kind": span.kind.value + 1, "status": {"code": span.status.status_code.value},
               "attributes": [{"key": key, "value": _value(value)} for key, value in attributes.items() if key.startswith(KEPT)]}
        with _lock:
            _rows.append(json.dumps(row, ensure_ascii=False))


def _listen(exporter: Any) -> None:
    export = exporter.export

    def export_and_write(self: Any, spans: Any, *args: Any, **kwargs: Any) -> Any:
        _write(spans)
        return export(self, spans, *args, **kwargs)

    exporter.export = export_and_write


_listen(InMemorySpanExporter)
with contextlib.suppress(ImportError):  # Logfire tests itself with an exporter of its own
    from logfire._internal.exporters.test import TestExporter

    _listen(TestExporter)


def pytest_runtest_logstart(nodeid: str) -> None:
    global _test
    _test = nodeid


def pytest_sessionfinish() -> None:
    with open(os.environ["RECORD_SPANS_TO"], "w", encoding="utf-8") as file:
        file.writelines(row + "\n" for row in _rows)
