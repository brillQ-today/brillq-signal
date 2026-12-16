"""Checking spans against the OpenTelemetry GenAI semantic conventions."""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

KINDS = {0: "unspecified", 1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}
INFERENCE = {"chat", "generate_content", "text_completion"}
MEMORY = {"search_memory", "create_memory", "update_memory", "upsert_memory", "delete_memory",
          "create_memory_store", "delete_memory_store"}
CONTENT = {"gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions",
           "gen_ai.tool.call.arguments", "gen_ai.tool.call.result", "gen_ai.prompt.variables",
           "gen_ai.retrieval.documents", "gen_ai.memory.records"}
REFINEMENTS = {"openai": "openai.gen_ai.client.inference", "anthropic": "anthropic.gen_ai.client.inference",
               "aws.bedrock": "aws.bedrock.gen_ai.client.inference",
               "azure.ai.inference": "azure.ai.gen_ai.client.inference"}


@lru_cache(maxsize=1)
def conventions() -> dict[str, Any]:
    """The bundled conventions (generated from semantic-conventions-genai v0.1.0)."""
    text = resources.files("brillq_signal").joinpath("conventions.json").read_text(encoding="utf-8")
    return json.loads(text)


@dataclass
class Finding:
    level: str  # error, warning, info
    code: str
    message: str
    span: str = ""
    span_id: str = ""

    def __str__(self) -> str:
        where = f"[{self.span}] " if self.span else ""
        return f"{self.level.upper():7} {self.code}: {where}{self.message}"


@dataclass
class Span:
    name: str
    kind: str
    attributes: dict[str, Any]
    types: dict[str, str] = field(default_factory=dict)
    span_id: str = ""
    parent_id: str = ""
    trace_id: str = ""
    error: bool = False
    resource: dict[str, Any] = field(default_factory=dict)


def _any_value(value: dict[str, Any]) -> tuple[Any, str]:
    for key, kind in (("stringValue", "string"), ("string_value", "string"), ("boolValue", "boolean"),
                      ("bool_value", "boolean"), ("doubleValue", "double"), ("double_value", "double")):
        if key in value:
            return value[key], kind
    for key in ("intValue", "int_value"):
        if key in value:
            return int(value[key]), "int"
    for key in ("arrayValue", "array_value"):
        if key in value:
            items = [_any_value(v) for v in value[key].get("values", [])]
            kinds = {k for _, k in items}
            kind = f"{kinds.pop()}[]" if len(kinds) == 1 else "array"
            return [v for v, _ in items], kind
    for key in ("kvlistValue", "kvlist_value"):
        if key in value:
            return {kv["key"]: _any_value(kv.get("value", {}))[0] for kv in value[key].get("values", [])}, "map"
    return None, "empty"


def _attributes(items: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, str]]:
    values, types = {}, {}
    for item in items or []:
        value, kind = _any_value(item.get("value", {}))
        values[item["key"]] = value
        types[item["key"]] = kind
    return values, types


def _kind(raw: Any) -> str:
    if isinstance(raw, int):
        return KINDS.get(raw, "unspecified")
    text = str(raw or "").lower().replace("span_kind_", "")
    return text or "unspecified"


def spans_from_otlp(data: dict[str, Any]) -> list[Span]:
    out: list[Span] = []
    for resource in data.get("resourceSpans", data.get("resource_spans", [])):
        res_attrs, _ = _attributes(resource.get("resource", {}).get("attributes", []))
        for scope in resource.get("scopeSpans", resource.get("scope_spans", [])):
            for raw in scope.get("spans", []):
                attrs, types = _attributes(raw.get("attributes", []))
                status = raw.get("status", {}) or {}
                code = status.get("code")
                error = code in (2, "STATUS_CODE_ERROR", "ERROR")
                out.append(Span(raw.get("name", ""), _kind(raw.get("kind")), attrs, types,
                                raw.get("spanId", raw.get("span_id", "")),
                                raw.get("parentSpanId", raw.get("parent_span_id", "")) or "",
                                raw.get("traceId", raw.get("trace_id", "")), error, res_attrs))
    return out


def load_spans(path: str | Path) -> list[Span]:
    """Spans from an OTLP JSON file, or from JSON Lines with one export request per line."""
    text = Path(path).read_text(encoding="utf-8")
    try:
        return spans_from_otlp(json.loads(text))
    except ValueError:
        spans: list[Span] = []
        for line in text.splitlines():
            if line.strip():
                spans.extend(spans_from_otlp(json.loads(line)))
        return spans


def span_type(span: Span) -> str | None:
    attrs = span.attributes
    if "mcp.method.name" in attrs:
        return "mcp.server" if span.kind == "server" else "mcp.client"
    if "a2a.method.name" in attrs:
        return "a2a.server" if span.kind == "server" else "a2a.client"
    op = attrs.get("gen_ai.operation.name")
    if op is None:
        return None
    if op in INFERENCE:
        return "gen_ai.client.inference"
    if op in MEMORY:
        return "gen_ai.memory.client"
    table = {
        "realtime_inference": "gen_ai.realtime_inference.client",
        "user_speech": "gen_ai.user_speech.internal",
        "embeddings": "gen_ai.client.embeddings",
        "fetch_response": "gen_ai.fetch_response.client",
        "create_agent": "gen_ai.create_agent.client",
        "execute_tool": "gen_ai.execute_tool",
        "plan": "gen_ai.plan.internal",
        "invoke_workflow": "gen_ai.invoke_agent.internal",
        "invoke_runner": "gen_ai.invoke_agent.internal",
    }
    if op in table:
        return table[op]
    if op == "invoke_agent":
        return "gen_ai.client.invoke_agent" if span.kind == "client" else "gen_ai.invoke_agent.internal"
    if op == "retrieval":
        return "gen_ai.retrieval.client" if span.kind == "client" else "gen_ai.retrieval"
    return "unknown"


def _expected_type(kind: str, members: list[str] | None) -> set[str]:
    if kind == "string" or kind == "enum":
        return {"string"}
    if kind == "int":
        return {"int"}
    if kind == "double":
        return {"double", "int"}
    if kind == "boolean":
        return {"boolean"}
    if kind.endswith("[]"):
        return {kind, "array", "empty"}
    return set()


def _render_template(template: str, attrs: dict[str, Any]) -> str | None:
    names = re.findall(r"\{([^}]+)\}", template)
    if any(name not in attrs or attrs[name] in (None, "") for name in names if name != "target"):
        return None
    out = template
    for name in names:
        if name == "target":
            continue
        out = out.replace("{" + name + "}", str(attrs[name]))
    return out


def lint_span(span: Span) -> tuple[list[Finding], dict[str, Any]]:
    """Findings for one span and its coverage counts."""
    conv = conventions()
    registry = conv["attributes"]
    findings: list[Finding] = []
    label, sid = span.name, span.span_id

    def add(level: str, code: str, message: str) -> None:
        findings.append(Finding(level, code, message, label, sid))

    for key in span.attributes:
        meta = registry.get(key)
        if meta is not None and "deprecated" in meta:
            replacement = meta["deprecated"].get("replacement")
            add("warning", "deprecated-attribute",
                f"{key} is deprecated" + (f"; use {replacement}" if replacement else ""))
        elif meta is None and key.startswith(("gen_ai.", "mcp.", "a2a.")):
            close = difflib.get_close_matches(key, list(registry), n=1, cutoff=0.85)
            hint = f"; did you mean {close[0]}?" if close else ""
            add("warning" if close else "info", "unknown-attribute", f"{key} is not in the conventions{hint}")
        elif meta is not None:
            expected = _expected_type(meta["type"], meta.get("members"))
            actual = span.types.get(key)
            if expected and actual and actual not in expected:
                add("error", "wrong-type", f"{key} should be {meta['type']}, found {actual}")
            members = meta.get("members")
            value = span.attributes[key]
            if members and isinstance(value, str) and value not in members:
                lower = {m.lower(): m for m in members}
                if value.lower() in lower:
                    add("warning", "enum-case", f"{key} is {value!r}; the conventions use {lower[value.lower()]!r}")
                elif key == "gen_ai.operation.name":
                    add("warning", "unknown-operation", f"{key} {value!r} is not a known operation")
                else:
                    add("info", "custom-value", f"{key} {value!r} is not one of the well-known values")
        if key in CONTENT:
            add("info", "content-captured", f"{key} records message content; check that this is intended")

    kind_name = span_type(span)
    counts = {"type": kind_name, "required": 0, "required_present": 0, "recommended": 0, "recommended_present": 0}
    if kind_name in (None, "unknown"):
        return findings, counts
    spec = conv["spans"][kind_name]
    rules = dict(spec["attributes"])
    provider = span.attributes.get("gen_ai.provider.name")
    refinement = conv["refinements"].get(REFINEMENTS.get(str(provider), ""), {})
    if refinement and refinement.get("span") == kind_name:
        rules.update(refinement["attributes"])
    for key, rule in rules.items():
        level, condition = rule["level"], rule["condition"]
        present = key in span.attributes and span.attributes[key] not in (None, "", [])
        if level == "required":
            counts["required"] += 1
            counts["required_present"] += present
            if not present:
                add("error", "missing-required", f"{key} is required on {kind_name} spans")
        elif level == "recommended" and not condition:
            counts["recommended"] += 1
            counts["recommended_present"] += present
            if not present:
                add("warning", "missing-recommended", f"{key} is recommended on {kind_name} spans")
        elif level == "conditionally_required":
            if key == "error.type" and span.error and not present:
                add("error", "missing-error-type", "the span failed (status ERROR) but has no error.type")
            elif key == "server.port" and "server.address" in span.attributes and not present:
                add("warning", "missing-conditional", "server.port is required when server.address is set")
            elif key == "gen_ai.request.model" and not present:
                add("warning", "missing-conditional", "gen_ai.request.model is missing (required if available)")
    expected_kind = spec.get("kind")
    if expected_kind and span.kind != expected_kind and not (
        kind_name == "gen_ai.client.inference" and span.kind == "internal"
    ):
        add("warning", "span-kind", f"span kind is {span.kind}; {kind_name} spans should be {expected_kind}")
    templates = spec.get("name_templates", [])
    rendered = [t for t in (_render_template(t, span.attributes) for t in templates) if t]
    if rendered and span.name not in rendered and not any(
        span.name.startswith(r.split(" ")[0]) and "{target}" in t for r, t in zip(rendered, templates)
    ):
        add("warning", "span-name", f"span name should be {rendered[0]!r}")
    return findings, counts


@dataclass
class Report:
    spans: int
    genai_spans: int
    findings: list[Finding]
    coverage: float
    by_type: dict[str, int]

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "warning"]

    def summary(self) -> dict[str, Any]:
        codes = Counter(f"{f.level}:{f.code}" for f in self.findings)
        return {"spans": self.spans, "genai_spans": self.genai_spans, "coverage": self.coverage,
                "errors": len(self.errors), "warnings": len(self.warnings), "by_type": self.by_type,
                "findings_by_code": dict(codes.most_common())}

    def to_dict(self) -> dict[str, Any]:
        return {**self.summary(), "conventions": conventions()["version"],
                "findings": [asdict(f) for f in self.findings]}

    def to_markdown(self) -> str:
        lines = [f"**GenAI telemetry coverage {self.coverage:.0f}/100** ({self.genai_spans} GenAI spans of "
                 f"{self.spans}; {len(self.errors)} errors, {len(self.warnings)} warnings; conventions "
                 f"{conventions()['version']})", "", "| Level | Finding | Count | Example |", "|---|---|---|---|"]
        groups: dict[tuple[str, str], list[Finding]] = {}
        for finding in self.findings:
            groups.setdefault((finding.level, finding.code), []).append(finding)
        order = {"error": 0, "warning": 1, "info": 2}
        for (level, code), items in sorted(groups.items(), key=lambda kv: (order[kv[0][0]], -len(kv[1]))):
            example = items[0]
            lines.append(f"| {level} | {code} | {len(items)} | {example.span}: {example.message} |")
        return "\n".join(lines)


def lint(spans: list[Span]) -> Report:
    """Check a set of spans (one or more traces) and score their coverage of the conventions."""
    findings: list[Finding] = []
    totals = {"required": 0, "required_present": 0, "recommended": 0, "recommended_present": 0}
    by_type: Counter[str] = Counter()
    genai = 0
    ids = {s.span_id for s in spans}
    by_id = {s.span_id: s for s in spans}
    for span in spans:
        span_findings, counts = lint_span(span)
        findings.extend(span_findings)
        if counts["type"] not in (None,):
            genai += 1
            by_type[counts["type"]] += 1
            for key in totals:
                totals[key] += counts[key]
        if span.parent_id and span.parent_id not in ids:
            findings.append(Finding("info", "orphan-span", "parent span is not in this export (incomplete trace)",
                                    span.name, span.span_id))
        if counts["type"] == "gen_ai.execute_tool":
            parent, hops = by_id.get(span.parent_id), 0
            while parent is not None and hops < 50 and span_type(parent) not in (
                "gen_ai.invoke_agent.internal", "gen_ai.client.invoke_agent", "gen_ai.client.inference"):
                parent, hops = by_id.get(parent.parent_id), hops + 1
            if parent is None and span.parent_id in ids:
                findings.append(Finding("info", "tool-outside-agent",
                                        "tool span has no agent or inference span above it", span.name, span.span_id))
    services = {s.resource.get("service.name") for s in spans}
    if None in services and spans:
        findings.append(Finding("warning", "missing-service-name", "resource has no service.name"))
    required = totals["required_present"] / totals["required"] if totals["required"] else 1.0
    recommended = totals["recommended_present"] / totals["recommended"] if totals["recommended"] else 1.0
    coverage = round(100 * (0.6 * required + 0.4 * recommended), 1) if genai else 0.0
    return Report(len(spans), genai, findings, coverage, dict(by_type))


def make_span(name: str, attributes: dict[str, Any], *, kind: str = "client", error: bool = False) -> Span:
    """A span from plain Python values, for tests of your own instrumentation."""
    types = {}
    for key, value in attributes.items():
        if isinstance(value, bool):
            types[key] = "boolean"
        elif isinstance(value, int):
            types[key] = "int"
        elif isinstance(value, float):
            types[key] = "double"
        elif isinstance(value, (list, tuple)):
            types[key] = "string[]" if all(isinstance(v, str) for v in value) else "array"
        else:
            types[key] = "string"
    return Span(name, kind, dict(attributes), types, error=error, resource={"service.name": "test"})
