"""Checking spans against the OpenTelemetry GenAI semantic conventions."""

from __future__ import annotations

import difflib
import json
import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

from .content import problem

KINDS = {0: "unspecified", 1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}
INFERENCE = {"chat", "generate_content", "text_completion"}
MEMORY = {"search_memory", "create_memory", "update_memory", "upsert_memory", "delete_memory",
          "create_memory_store", "delete_memory_store"}
CONTENT = {"gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions",
           "gen_ai.tool.call.arguments", "gen_ai.tool.call.result", "gen_ai.prompt.variables",
           "gen_ai.retrieval.documents", "gen_ai.retrieval.query.text", "gen_ai.memory.records",
           "gen_ai.memory.query.text", "gen_ai.prompt", "gen_ai.completion"}
# The form in which older instrumentations record each message, such as gen_ai.prompt.0.content.
NUMBERED_CONTENT = re.compile(r"gen_ai\.(prompt|completion)\.\d+\.")
# The names that belong to the conventions. An attribute of anybody else is left alone.
NAMESPACES = ("gen_ai.", "mcp.", "a2a.", "openai.", "aws.bedrock.")
# Recommended or required without a condition, although only the caller or the provider can give the value: a request
# without a temperature is complete. When one of these is missing, the span is not at fault.
ONLY_WHEN_GIVEN = {"gen_ai.request.temperature", "gen_ai.request.top_p", "gen_ai.request.top_k", "gen_ai.request.max_tokens",
                   "gen_ai.request.stop_sequences", "gen_ai.request.presence_penalty", "gen_ai.request.frequency_penalty",
                   "openai.response.system_fingerprint", "aws.bedrock.guardrail.id", "aws.bedrock.knowledge_base.id"}
# Refinements of span types for each provider. A refinement applies to the span type it names.
REFINEMENTS = {"openai": ("openai.gen_ai.client.inference", "openai.fetch_response.client"),
               "anthropic": ("anthropic.gen_ai.client.inference",),
               "aws.bedrock": ("aws.bedrock.gen_ai.client.inference",),
               "azure.ai.inference": ("azure.ai.gen_ai.client.inference",)}
# Attributes that spans of any kind carry to belong to an agent or a conversation.
CONTEXT = ("gen_ai.agent.", "gen_ai.main_agent.", "gen_ai.conversation.")
AGENT_LIKE = {"gen_ai.invoke_agent.internal", "gen_ai.client.invoke_agent", "gen_ai.client.inference"}
# MCP requests that concern a tool, a prompt or a resource, and the attribute that says which one.
MCP_SUBJECT = {"tools/call": ("gen_ai.tool.name", "gen_ai.operation.name"), "prompts/get": ("gen_ai.prompt.name",),
               "resources/read": ("mcp.resource.uri",), "resources/subscribe": ("mcp.resource.uri",),
               "resources/unsubscribe": ("mcp.resource.uri",)}


@lru_cache(maxsize=1)
def conventions() -> dict[str, Any]:
    """The bundled conventions (generated from semantic-conventions-genai v0.1.0)."""
    text = resources.files("brillq_signal").joinpath("conventions.json").read_text(encoding="utf-8")
    data: dict[str, Any] = json.loads(text)
    return data


def _printable(text: str) -> str:
    """Names from a trace on one line, without characters that a terminal acts on or cannot print."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]+", " ", text)


@dataclass
class Finding:
    level: str  # error, warning, info
    code: str
    message: str
    span: str = ""
    span_id: str = ""
    attribute: str = ""

    def __str__(self) -> str:
        where = f"[{self.span}] " if self.span else ""
        return _printable(f"{self.level.upper():7} {self.code}: {where}{self.message}")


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
    ok: bool = False  # the status was set to OK, which is something else than leaving it unset


def _field(item: Any, *names: str) -> Any:
    """The first of the given fields that is set. JSON written by protobuf libraries can hold null for unset ones."""
    if isinstance(item, dict):
        for name in names:
            if item.get(name) is not None:
                return item[name]
    return None


def _items(item: Any, *names: str) -> list[Any]:
    value = _field(item, *names)
    return value if isinstance(value, list) else []


def _list_type(kinds: set[str]) -> str:
    """The type of a list: string[] when all items are strings, array when it is empty, mixed[] otherwise."""
    return f"{next(iter(kinds))}[]" if len(kinds) == 1 else "mixed[]" if kinds else "array"


def _any_value(value: Any) -> tuple[Any, str]:
    for kind, names in (("string", ("stringValue", "string_value")), ("boolean", ("boolValue", "bool_value")),
                        ("double", ("doubleValue", "double_value")), ("bytes", ("bytesValue", "bytes_value"))):
        found = _field(value, *names)
        if found is not None:
            return found, kind
    number = _field(value, "intValue", "int_value")
    if number is not None:
        try:
            return int(number), "int"
        except (ValueError, TypeError, OverflowError):
            return number, "string" if isinstance(number, str) else "invalid"
    array = _field(value, "arrayValue", "array_value")
    if array is not None:
        items = [_any_value(v) for v in _items(array, "values")]
        return [v for v, _ in items], _list_type({k for _, k in items})
    pairs = _field(value, "kvlistValue", "kvlist_value")
    if pairs is not None:
        return _attributes(_items(pairs, "values"))[0], "map"
    return None, "empty"


def _attributes(items: list[Any]) -> tuple[dict[str, Any], dict[str, str]]:
    values, types = {}, {}
    for item in items:
        key = _field(item, "key")
        if key is not None:
            values[str(key)], types[str(key)] = _any_value(_field(item, "value"))
    return values, types


def _kind(raw: Any) -> str:
    text = str(raw or "").lower().replace("span_kind_", "")
    if text.isdecimal():
        return KINDS.get(int(text), "unspecified")
    return text or "unspecified"


def _parent(raw: Any) -> str:
    parent = str(_field(raw, "parentSpanId", "parent_span_id") or "")
    return parent if parent.strip("0") else ""  # some exporters write zeros for a span without a parent


def spans_from_otlp(data: dict[str, Any]) -> list[Span]:
    """Spans of one OTLP export request, with field names in camelCase or snake_case."""
    out: list[Span] = []
    for resource in _items(data, "resourceSpans", "resource_spans"):
        res_attrs, _ = _attributes(_items(_field(resource, "resource"), "attributes"))
        for scope in _items(resource, "scopeSpans", "scope_spans", "instrumentationLibrarySpans"):
            for raw in _items(scope, "spans"):
                attrs, types = _attributes(_items(raw, "attributes"))
                status = str(_field(_field(raw, "status"), "code")).upper().removeprefix("STATUS_CODE_")
                out.append(Span(str(_field(raw, "name") or ""), _kind(_field(raw, "kind")), attrs, types,
                                str(_field(raw, "spanId", "span_id") or ""), _parent(raw),
                                str(_field(raw, "traceId", "trace_id") or ""), status in ("2", "ERROR"), res_attrs,
                                status in ("1", "OK")))
    return out


def _documents(text: str) -> Iterator[Any]:
    """The JSON values in a text, one after another: a single one, JSON Lines, or indented ones in a row."""
    decoder = json.JSONDecoder()
    start = re.compile(r"[^ \t\r\n]")
    at = 0
    while found := start.search(text, at):
        value, at = decoder.raw_decode(text, found.start())
        yield value


def load_spans(path: str | Path) -> list[Span]:
    """Spans from an OTLP JSON file: one export request, a list of them, or several in a row (JSON Lines).
    Requests with logs or metrics are passed over. ValueError says that the file holds no OTLP data."""
    data = Path(path).read_bytes()
    spans: list[Span] = []
    signals = {"resourceSpans", "resource_spans", "resourceLogs", "resource_logs", "resourceMetrics", "resource_metrics"}
    found = False
    try:
        for document in _documents(data.decode(json.detect_encoding(data))):
            for request in document if isinstance(document, list) else [document]:
                if isinstance(request, dict) and signals & request.keys():
                    found = True
                    spans.extend(spans_from_otlp(request))
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} is not valid JSON ({error.msg} at line {error.lineno}, column {error.colno})") from None
    except UnicodeDecodeError:
        raise ValueError(f"{path} is not UTF-8 text") from None
    if not found:
        raise ValueError(f"{path} holds no OTLP traces (no resourceSpans)")
    return spans


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _operation(attrs: dict[str, Any]) -> str:
    return _text(attrs.get("gen_ai.operation.name")).lower()  # another letter case is a finding of its own


def span_type(span: Span) -> str | None:
    """The span type in the conventions, None for a span that is not about GenAI, or "unknown" when its
    attributes say that it is, but the operation is missing or is not a known one."""
    attrs = span.attributes
    if "mcp.method.name" in attrs:
        return "mcp.server" if span.kind == "server" else "mcp.client"
    if "a2a.method.name" in attrs:
        return "a2a.server" if span.kind == "server" else "a2a.client"
    op = _operation(attrs)
    if not op:
        about = any(key.startswith("gen_ai.") and not key.startswith(CONTEXT) for key in attrs)
        return "unknown" if about else None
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


def _expected_type(kind: str) -> set[str]:
    if kind == "string" or kind == "enum":
        return {"string"}
    if kind == "int":
        return {"int"}
    if kind == "double":
        return {"double", "int"}
    if kind == "boolean":
        return {"boolean"}
    if kind.endswith("[]"):
        return {kind, "array"}
    return set()


def _fill(span: Span, template: str) -> tuple[str, bool]:
    """A name template with the values of the span, and whether all of them are known. What is not known is left out."""
    words = []
    for word in template.split(" "):
        if word.startswith("{"):
            keys = ("gen_ai.tool.name", "gen_ai.prompt.name") if word == "{target}" else (word[1:-1],)
            word = next((str(span.attributes[key]) for key in keys if span.attributes.get(key) not in (None, "")), "")
        words.append(word)
    return " ".join(filter(None, words)), all(words)


def _expected_name(span: Span, templates: list[str]) -> str:
    """The span name that the most specific template with known values gives. When no template has them all, the
    name is the operation alone."""
    filled = [_fill(span, template) for template in templates]
    return next((name for name, complete in filled if complete), filled[-1][0] if filled else "")


def _name_is_free(span: Span, expected: str) -> bool:
    """Whether another name is fine: an A2A request recorded on the HTTP or RPC span that carried it, an MCP span
    named after a target that no attribute gives, or a tool that adds its skill, resource or program to the name."""
    attrs = span.attributes
    if "a2a.method.name" in attrs and any(key.startswith(("http.", "rpc.")) for key in attrs):
        return True
    if expected == attrs.get("mcp.method.name"):
        return span.name.startswith(expected + " ")
    return _operation(attrs) == "execute_tool" and any(
        (span.name, True) == _fill(span, template)
        for refinement in conventions()["refinements"].values() for template in refinement.get("name_templates", ()))


@lru_cache(maxsize=4096)
def _intended(key: str) -> str | None:
    """The attribute that an unknown name most likely stands for: the same words with a spelling mistake, or
    with one word more or less. Names that differ in a whole word (total_tokens, input_tokens) are not matched."""
    registry = conventions()["attributes"]
    words = Counter(re.split(r"[._]", key.lower()))
    for candidate in difflib.get_close_matches(key, list(registry), n=5, cutoff=0.85):
        other = Counter(re.split(r"[._]", candidate))
        left, right = list((words - other).elements()), list((other - words).elements())
        same = len(left) == len(right) and all(
            difflib.SequenceMatcher(None, a, b).ratio() >= 0.7 for a, b in zip(left, right))
        if same or not left or not right:
            replacement = registry[candidate].get("deprecated", {}).get("replacement")
            return str(replacement or candidate)
    return None


def _applies(key: str, rule: dict[str, str], span: Span) -> bool | None:
    """Whether the condition of a requirement holds, or None when the span does not tell."""
    attrs, condition = span.attributes, rule["condition"]
    if not condition:
        return True
    for address in ("server.address", "client.address"):
        if f"`{address}` is set" in condition:
            return bool(attrs.get(address))
    if "`gen_ai.operation.name` is `invoke_agent`" in condition:
        if _operation(attrs) != "invoke_agent":
            return False
        return None if "applicable" in condition or "available" in condition else True
    if "streaming request" in condition:
        return attrs.get("gen_ai.request.stream") is True
    if "mcp.method.name" in attrs and any(key in subject for subject in MCP_SUBJECT.values()):
        return key in MCP_SUBJECT.get(_text(attrs["mcp.method.name"]), ())
    return None


def lint_span(span: Span) -> tuple[list[Finding], dict[str, Any]]:
    """Findings for one span and its coverage counts. The counts of a span with an unknown operation stay at
    zero, because nothing says what it should carry; one without an operation misses that attribute."""
    conv = conventions()
    registry = conv["attributes"]
    findings: list[Finding] = []
    label, sid = span.name, span.span_id

    def add(level: str, code: str, message: str, attribute: str = "") -> None:
        findings.append(Finding(level, code, message, label, sid, attribute))

    for key, value in span.attributes.items():
        meta = registry.get(key)
        if meta is not None and "deprecated" in meta:
            replacement = meta["deprecated"].get("replacement")
            add("warning", "deprecated-attribute",
                f"{key} is deprecated" + (f"; use {replacement}" if replacement else ""), key)
        elif meta is None and key.startswith(NAMESPACES):
            close = None if NUMBERED_CONTENT.match(key) else _intended(key)
            hint = f"; did you mean {close}?" if close else ""
            add("warning" if close else "info", "unknown-attribute", f"{key} is not in the conventions{hint}", key)
        elif meta is not None:
            expected = _expected_type(meta["type"])
            actual = span.types.get(key)
            if expected and actual not in (None, "empty") and actual not in expected:  # one without a value counts as missing
                add("error", "wrong-type", f"{key} should be {'string' if meta['type'] == 'enum' else meta['type']}, found {actual}", key)
            schema = conv["content"].get(key)
            wrong = problem(value, schema) if schema and value is not None else None
            if wrong:
                add("error", "wrong-content", f"{key} does not follow its JSON schema: {wrong}", key)
            members = meta.get("members")
            if members and isinstance(value, str) and value not in members:
                lower = {m.lower(): m for m in members}
                if value.lower() in lower:
                    add("warning", "enum-case", f"{key} is {value!r}; the conventions use {lower[value.lower()]!r}", key)
                elif key == "gen_ai.operation.name":
                    add("warning", "unknown-operation", f"{key} {value!r} is not a known operation", key)
                else:
                    add("info", "custom-value", f"{key} {value!r} is not one of the well-known values", key)
        if key in CONTENT or (NUMBERED_CONTENT.match(key) and key.endswith(".content")):
            add("info", "content-captured", f"{key} records message content; check that this is intended", key)

    kind_name = span_type(span)
    counts: dict[str, Any] = {"type": kind_name, "required": 0, "required_present": 0,
                              "recommended": 0, "recommended_present": 0}
    if kind_name is None:
        return findings, counts
    reason = span.attributes.get("error.type")
    if span.error and not reason:
        add("error", "missing-error-type", "the span failed (status ERROR) but has no error.type", "error.type")
    elif reason and not span.error:
        add("warning", "missing-error-status", "the span has an error.type, but its status is not ERROR", "error.type")
    if span.ok:
        add("warning", "status-ok", "the status is OK; the conventions leave it unset when nothing failed")
    if kind_name == "unknown":
        if not _operation(span.attributes):
            counts["required"] = 1
            add("error", "missing-required", "gen_ai.operation.name is required on GenAI spans", "gen_ai.operation.name")
        return findings, counts
    spec = conv["spans"][kind_name]
    rules = dict(spec["attributes"])
    provider = _text(span.attributes.get("gen_ai.provider.name")).lower()
    for name in REFINEMENTS.get(provider, ()):
        if conv["refinements"][name]["span"] == kind_name:
            rules.update(conv["refinements"][name]["attributes"])
    templates = spec.get("name_templates", [])
    for key, rule in rules.items():
        if key in ONLY_WHEN_GIVEN:
            continue
        level = rule["level"]
        present = span.attributes.get(key) not in (None, "", [])
        applies = _applies(key, rule, span)
        if level == "required":
            counts["required"] += 1
            counts["required_present"] += present
            if not present:
                add("error", "missing-required", f"{key} is required on {kind_name} spans", key)
        elif level == "recommended" and applies:
            counts["recommended"] += 1
            counts["recommended_present"] += present
            if not present:
                add("warning", "missing-recommended", f"{key} is recommended on {kind_name} spans", key)
        elif level == "conditionally_required" and not present:
            if key == "server.port" and applies:
                add("warning", "missing-conditional", "server.port is required when server.address is set", key)
            elif key == "gen_ai.request.model" and any(key in template for template in templates):
                add("warning", "missing-conditional", "gen_ai.request.model is missing (required if available)", key)
            elif applies:
                add("warning", "missing-conditional", f"{key} is required on {span.attributes['mcp.method.name']} spans", key)
    expected_kind = spec.get("kind")
    # A model or a memory in the same process may be an internal span, but the providers in the list all answer from
    # another one.
    same_process = kind_name in ("gen_ai.client.inference", "gen_ai.memory.client") and \
        provider not in registry["gen_ai.provider.name"]["members"]
    if expected_kind and span.kind != expected_kind and not (same_process and span.kind == "internal"):
        add("warning", "span-kind", f"span kind is {span.kind}; {kind_name} spans should be {expected_kind}")
    right_name = _expected_name(span, templates)
    if right_name and span.name != right_name and not _name_is_free(span, right_name):
        add("warning", "span-name", f"span name should be {right_name!r}")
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
        lines = [f"**GenAI telemetry coverage {self.coverage:g}/100** ({self.genai_spans} GenAI spans of "
                 f"{self.spans}; {len(self.errors)} errors, {len(self.warnings)} warnings; conventions "
                 f"{conventions()['version']})", "", "| Level | Finding | Count | Example |", "|---|---|---|---|"]
        groups: dict[tuple[str, str], list[Finding]] = {}
        for finding in self.findings:
            groups.setdefault((finding.level, finding.code), []).append(finding)
        order = {"error": 0, "warning": 1, "info": 2}
        for (level, code), items in sorted(groups.items(), key=lambda kv: (order[kv[0][0]], -len(kv[1]))):
            example = items[0]
            text = _printable(f"{example.span}: {example.message}").replace("&", "&amp;").replace("<", "&lt;")
            lines.append(f"| {level} | {code} | {len(items)} | {text.replace('|', chr(92) + '|')} |")
        return "\n".join(lines)


def _outside_agents(spans: list[Span], types: list[str | None]) -> set[int]:
    """Positions of the spans with a complete line of ancestors, none of which is an agent or inference span."""
    # Span ids are unique within a trace only, and OTLP does not fix the letter case of their digits.
    at = {(s.trace_id.lower(), s.span_id.lower()): i for i, s in enumerate(spans) if s.span_id}
    outside: dict[int, bool] = {}  # also the answer for the ancestors of a span, so that each is looked at once
    for start in range(len(spans)):
        line: list[int] = []
        node: int | None = start
        verdict = True
        on_line: set[int] = set()
        while node is not None and node not in outside:
            line.append(node)
            on_line.add(node)
            span = spans[node]
            node = at.get((span.trace_id.lower(), span.parent_id.lower())) if span.parent_id else None
            if (span.parent_id and node is None) or node in on_line:
                verdict = False  # the export does not hold the whole line, or it is a circle
                node = None
            elif node is not None and types[node] in AGENT_LIKE:
                verdict = False
                node = None
        if node is not None:
            verdict = outside[node]
        for i in line:
            outside[i] = verdict
    return {i for i, verdict in outside.items() if verdict}


def lint(spans: list[Span]) -> Report:
    """Check a set of spans (one or more traces) and score their coverage of the conventions: 60% for required
    and 40% for recommended attributes, or the required ones alone when nothing is recommended for the spans."""
    findings: list[Finding] = []
    totals = {"required": 0, "required_present": 0, "recommended": 0, "recommended_present": 0}
    by_type: Counter[str] = Counter()
    genai = 0
    ids = {(s.trace_id.lower(), s.span_id.lower()) for s in spans}
    outside = _outside_agents(spans, [span_type(s) for s in spans])
    for position, span in enumerate(spans):
        span_findings, counts = lint_span(span)
        findings.extend(span_findings)
        if counts["type"] is not None:
            genai += 1
            by_type[counts["type"]] += 1
            for key in totals:
                totals[key] += counts[key]
        if span.parent_id and (span.trace_id.lower(), span.parent_id.lower()) not in ids:
            findings.append(Finding("info", "orphan-span", "parent span is not in this export (incomplete trace)",
                                    span.name, span.span_id))
        if counts["type"] == "gen_ai.execute_tool" and position in outside:
            findings.append(Finding("info", "tool-outside-agent",
                                    "tool span has no agent or inference span above it", span.name, span.span_id))
    if any(not s.resource.get("service.name") for s in spans):
        findings.append(Finding("warning", "missing-service-name", "resource has no service.name"))
    required = totals["required_present"] / totals["required"] if totals["required"] else 1.0
    recommended = totals["recommended_present"] / totals["recommended"] if totals["recommended"] else required
    # Rounded down, so that 100 means that nothing is missing; without a span that can be judged there is no score.
    coverage = math.floor(1000 * (0.6 * required + 0.4 * recommended) + 1e-6) / 10 if totals["required"] else 0.0
    return Report(len(spans), genai, findings, coverage, dict(by_type))


def _python_type(value: Any) -> str:
    for kind, name in ((bool, "boolean"), (int, "int"), (float, "double"), (str, "string"), (bytes, "bytes")):
        if isinstance(value, kind):
            return name
    if isinstance(value, (list, tuple)):
        return _list_type({_python_type(item) for item in value})
    return "map" if isinstance(value, dict) else "empty" if value is None else "string"


def make_span(name: str, attributes: dict[str, Any], *, kind: str = "client", error: bool = False, ok: bool = False) -> Span:
    """A span from plain Python values, for tests of your own instrumentation. Without error and ok its status is unset."""
    types = {key: _python_type(value) for key, value in attributes.items()}
    return Span(name, _kind(kind), dict(attributes), types, error=error, resource={"service.name": "test"}, ok=ok)
