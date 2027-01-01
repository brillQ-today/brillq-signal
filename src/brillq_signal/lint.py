"""Checking spans against the OpenTelemetry GenAI semantic conventions."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .content import problem
from .rules import Conventions, conventions

KINDS = {0: "unspecified", 1: "internal", 2: "server", 3: "client", 4: "producer", 5: "consumer"}
# Findings about something that is not there. All other errors and warnings are about something that is there and wrong.
MISSING = {"missing-required", "missing-conditional", "missing-recommended", "missing-error-type", "missing-service-name"}
# The form in which older instrumentations record each message, such as gen_ai.prompt.0.content.
NUMBERED_CONTENT = re.compile(r"gen_ai\.(prompt|completion)\.\d+\.")
# The names that belong to the conventions. An attribute of anybody else is left alone.
NAMESPACES = ("gen_ai.", "mcp.", "a2a.", "openai.", "aws.bedrock.")
# Recommended or required without a condition, although only the caller or the provider can give the value: a request
# without a temperature is complete. When one of these is missing, the span is not at fault.
ONLY_WHEN_GIVEN = {"gen_ai.request.temperature", "gen_ai.request.top_p", "gen_ai.request.top_k", "gen_ai.request.max_tokens",
                   "gen_ai.request.stop_sequences", "gen_ai.request.presence_penalty", "gen_ai.request.frequency_penalty",
                   "openai.response.system_fingerprint", "aws.bedrock.guardrail.id", "aws.bedrock.knowledge_base.id"}
# Attributes that spans of any kind carry to belong to an agent or a conversation.
CONTEXT = ("gen_ai.agent.", "gen_ai.main_agent.", "gen_ai.conversation.")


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

    @property
    def about(self) -> str:
        """What the finding says: that something is "missing", that something recorded is "wrong", or a "note"."""
        return "note" if self.level == "info" else "missing" if self.code in MISSING else "wrong"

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


def _of_kind(types: dict[str, str], kind: str, otherwise: str) -> str:
    """The span type for this kind of span, or else the one for another kind."""
    return types.get(kind) or types.get(otherwise) or next(iter(types.values()))


def span_type(span: Span, against: Conventions | None = None) -> str | None:
    """The span type in the conventions, None for a span that is not about GenAI, or "unknown" when its
    attributes say that it is, but the operation is missing or is not a known one."""
    conv = conventions() if against is None else against
    attrs = span.attributes
    for method, types in conv["protocols"].items():
        if method in attrs:
            return _of_kind(types, span.kind, "client")
    operation = _operation(attrs)
    if not operation:
        about = any(key.startswith("gen_ai.") and not key.startswith(CONTEXT) for key in attrs)
        return "unknown" if about else None
    types = conv["operations"].get(operation)
    return _of_kind(types, span.kind, "internal") if types else "unknown"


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
    values = {key: span.attributes.get(key) for key in re.findall(r"\{(.+?)\}", template)}
    known = {key: str(value) for key, value in values.items() if value not in (None, "")}
    name = re.sub(r"( ?)\{(.+?)\}", lambda place: place[1] + known[place[2]] if place[2] in known else "", template)
    return name, known.keys() == values.keys()


def _expected_name(span: Span, templates: list[str]) -> str:
    """The span name that the most specific template with known values gives. When no template has them all, the
    name is the operation alone."""
    filled = [_fill(span, template) for template in templates]
    return next((name for name, complete in filled if complete), filled[-1][0] if filled else "")


def _name_is_free(span: Span, expected: str, kind_name: str, conv: Conventions) -> bool:
    """Whether another name is fine: an A2A request recorded on the HTTP or RPC span that carried it, an MCP span
    named after a target that no attribute gives, or a tool that adds its skill, resource or program to the name."""
    attrs = span.attributes
    if "a2a.method.name" in attrs and any(key.startswith(("http.", "rpc.")) for key in attrs):
        return True
    if expected == attrs.get("mcp.method.name"):
        return span.name.startswith(expected + " ")
    return kind_name in conv["tools"] and any(
        (span.name, True) == _fill(span, template)
        for refinement in conv["refinements"].values() for template in refinement.get("name_templates", ()))


def _applies(rule: dict[str, Any], span: Span) -> bool | None:
    """Whether the condition of a requirement holds, or None when the span does not tell."""
    attrs, when = span.attributes, rule.get("when")
    if when is None:
        return None if rule["condition"] else True
    if "operation" in when and _operation(attrs) != when["operation"]:
        return False
    if when.get("more"):  # the condition asks for something else too
        return None
    if "set" in when:
        return bool(attrs.get(when["set"]))
    if "true" in when:
        return attrs.get(when["true"]) is True
    if "methods" in when:
        return _text(attrs.get("mcp.method.name")) in when["methods"]
    return span.error if "failed" in when else True


@dataclass
class Tally:
    """What one span has to show. The keys of the first two are the attributes that the conventions ask for, with
    True for those that are there. The keys of the third are the recorded values, with True for those that hold: the
    attributes, and "name", "kind" and "status" for those of the span."""

    type: str | None = None  # None for a span that is not about GenAI, "unknown" when its operation is missing or unknown
    required: dict[str, bool] = field(default_factory=dict)
    recommended: dict[str, bool] = field(default_factory=dict)
    values: dict[str, bool] = field(default_factory=dict)


def _check_value(key: str, span: Span, conv: Conventions) -> Iterator[tuple[str, str, str]]:
    """Level, code and message of everything there is to say about a recorded attribute."""
    value, meta = span.attributes[key], conv["attributes"].get(key)
    if meta is None:
        close = None if NUMBERED_CONTENT.match(key) else conv.intended(key)
        hint = f"; did you mean {close}?" if close else ""
        yield "warning" if close else "info", "unknown-attribute", f"{key} is not in the conventions{hint}"
    elif "deprecated" in meta:
        replacement = meta["deprecated"].get("replacement")
        yield "warning", "deprecated-attribute", f"{key} is deprecated" + (f"; use {replacement}" if replacement else "")
    else:
        expected, actual = _expected_type(meta["type"]), span.types.get(key)
        if expected and actual is not None and actual not in expected:
            yield "error", "wrong-type", f"{key} should be {'string' if meta['type'] == 'enum' else meta['type']}, found {actual}"
        schema = conv["content"].get(key)
        reason = problem(value, schema) if schema else None
        if reason:
            yield "error", "wrong-content", f"{key} does not follow its JSON schema: {reason}"
        members = meta.get("members")
        if members and isinstance(value, str) and value not in members:
            lower = {member.lower(): member for member in members}
            if value.lower() in lower:
                yield "warning", "enum-case", f"{key} is {value!r}; the conventions use {lower[value.lower()]!r}"
            elif key == "gen_ai.operation.name":
                yield "warning", "unknown-operation", f"{key} {value!r} is not a known operation"
            else:
                yield "info", "custom-value", f"{key} {value!r} is not one of the well-known values"
    if key in conv["private"] or (NUMBERED_CONTENT.match(key) and key.endswith(".content")):
        yield "info", "content-captured", f"{key} records message content; check that this is intended"


def lint_span(span: Span, against: Conventions | None = None) -> tuple[list[Finding], Tally]:
    """Findings for one span, and what it has to show. Of a span with an unknown operation nothing is asked, because
    nothing says what it should carry; one without an operation misses that attribute."""
    conv = conventions() if against is None else against
    kind_name = span_type(span, conv)
    tally = Tally(kind_name)
    findings: list[Finding] = []
    attrs = span.attributes

    def add(level: str, code: str, message: str, attribute: str = "") -> None:
        findings.append(Finding(level, code, message, span.name, span.span_id, attribute))

    def ask(key: str, code: str, message: str) -> None:
        there = attrs.get(key) not in (None, "", [])
        (tally.recommended if code == "missing-recommended" else tally.required)[key] = there
        if not there:
            add("error" if code in ("missing-required", "missing-error-type") else "warning", code, message, key)

    for key, value in attrs.items():
        # Names outside the conventions' own, such as server.port, are theirs on GenAI spans only.
        ours = key.startswith(NAMESPACES) or (kind_name is not None and key in conv["attributes"])
        if ours and value is not None:  # an attribute without a value counts as missing
            found = [Finding(*about, span.name, span.span_id, key) for about in _check_value(key, span, conv)]
            tally.values[key] = all(finding.about != "wrong" for finding in found)
            findings += found

    if kind_name is None:
        return findings, tally
    reason = attrs.get("error.type")
    if span.error:
        ask("error.type", "missing-error-type", "the span failed (status ERROR) but has no error.type")
    elif reason:
        add("warning", "status-not-error", "the span has an error.type, but its status is not ERROR")
    if span.ok:
        add("warning", "status-ok", "the status is OK; the conventions leave it unset when nothing failed")
    tally.values["status"] = span.error or not (reason or span.ok)
    if kind_name == "unknown":
        if not _operation(attrs):
            ask("gen_ai.operation.name", "missing-required", "gen_ai.operation.name is required on GenAI spans")
        return findings, tally

    spec = conv["spans"][kind_name]
    rules = dict(spec["attributes"])
    provider = _text(attrs.get("gen_ai.provider.name")).lower()
    for refinement in conv["refinements"].values():
        if refinement["span"] == kind_name and refinement.get("provider") == provider:
            rules.update(refinement["attributes"])
    templates = spec["name_templates"]
    for key, rule in rules.items():
        if key in ONLY_WHEN_GIVEN or key == "error.type":
            continue
        level, applies = rule["level"], _applies(rule, span)
        if level == "required":
            ask(key, "missing-required", f"{key} is required on {kind_name} spans")
        elif level == "recommended" and applies:
            ask(key, "missing-recommended", f"{key} is recommended on {kind_name} spans")
        elif level == "conditionally_required" and applies:
            when = rule["when"]
            reason = f"when {when['set']} is set" if "set" in when else f"on {attrs['mcp.method.name']} spans"
            ask(key, "missing-conditional", f"{key} is required {reason}")
        elif level == "conditionally_required" and key == "gen_ai.request.model" and any(key in template for template in templates):
            ask(key, "missing-conditional", f"{key} is missing (required if available)")
    # A model or a memory in the same process may be an internal span where the conventions say so, but the providers
    # in their list all answer from another one.
    same_process = spec.get("same_process") and provider not in conv["attributes"]["gen_ai.provider.name"]["members"]
    tally.values["kind"] = span.kind == spec["kind"] or bool(same_process and span.kind == "internal")
    if not tally.values["kind"]:
        add("warning", "span-kind", f"span kind is {span.kind}; {kind_name} spans should be {spec['kind']}")
    right_name = _expected_name(span, templates)
    tally.values["name"] = not right_name or span.name == right_name or _name_is_free(span, right_name, kind_name, conv)
    if not tally.values["name"]:
        add("warning", "span-name", f"span name should be {right_name!r}")
    return findings, tally


@dataclass
class Report:
    """The findings of a set of spans and two scores from 0 to 100, which say different things. Completeness: how much
    of what the conventions ask for is there. Correctness: how many of the recorded values hold. A trace can have
    all of its attributes and still be wrong."""

    spans: int
    genai_spans: int
    findings: list[Finding]
    completeness: float
    correctness: float
    asked: int  # attributes that the conventions ask for on these spans
    missing: int
    values: int  # recorded values: attributes of the conventions, and the name, kind and status of each GenAI span
    wrong: int
    by_type: dict[str, int]
    version: str  # of the conventions

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "warning"]

    def summary(self) -> dict[str, Any]:
        codes = Counter(f"{f.level}:{f.code}" for f in self.findings)
        return {"spans": self.spans, "genai_spans": self.genai_spans,
                "completeness": self.completeness, "asked": self.asked, "missing": self.missing,
                "correctness": self.correctness, "values": self.values, "wrong": self.wrong,
                "errors": len(self.errors), "warnings": len(self.warnings), "by_type": self.by_type,
                "findings_by_code": dict(codes.most_common())}

    def scores(self) -> list[str]:
        """Both scores in words."""
        return [f"completeness {self.completeness:g}/100: {self.missing} of the {self.asked} attributes that the conventions ask for are missing",
                f"correctness {self.correctness:g}/100: {self.wrong} of the {self.values} recorded values are wrong"]

    def to_dict(self) -> dict[str, Any]:
        return {**self.summary(), "conventions": self.version,
                "findings": [{**asdict(f), "about": f.about} for f in self.findings]}

    def to_markdown(self) -> str:
        lines = [f"**GenAI telemetry: completeness {self.completeness:g}/100, correctness {self.correctness:g}/100** "
                 f"({self.genai_spans} GenAI spans of {self.spans}; {len(self.errors)} errors, {len(self.warnings)} warnings; "
                 f"conventions {self.version})", "", *(f"- {score}" for score in self.scores()), "",
                 "| About | Level | Finding | Count | Example |", "|---|---|---|---|---|"]
        groups: dict[tuple[str, str, str], list[Finding]] = {}
        for finding in self.findings:
            groups.setdefault((finding.about, finding.level, finding.code), []).append(finding)
        order = ("missing", "wrong", "note", "error", "warning", "info")
        for (about, level, code), items in sorted(groups.items(), key=lambda kv: (order.index(kv[0][0]), order.index(kv[0][1]), -len(kv[1]))):
            example = items[0]
            text = _printable(f"{example.span}: {example.message}").replace("&", "&amp;").replace("<", "&lt;")
            lines.append(f"| {about} | {level} | {code} | {len(items)} | {text.replace('|', chr(92) + '|')} |")
        return "\n".join(lines)


def _outside_agents(spans: list[Span], types: list[str | None], callers: list[str]) -> set[int]:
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
            elif node is not None and types[node] in callers:
                verdict = False
                node = None
        if node is not None:
            verdict = outside[node]
        for i in line:
            outside[i] = verdict
    return {i for i, verdict in outside.items() if verdict}


def _score(share: float) -> float:
    """From 0 to 100 with one decimal, rounded down, so that 100 means that nothing is missing or wrong."""
    return math.floor(1000 * share + 1e-6) / 10


def lint(spans: list[Span], against: Conventions | None = None) -> Report:
    """Check a set of spans (one or more traces). Completeness counts 60% for required and 40% for recommended
    attributes, or the required ones alone when nothing is recommended for the spans; correctness is the share of
    recorded values that hold. Both are 0 when there is nothing to judge. Without ``against`` the spans are checked
    against the conventions that come with the package."""
    conv = conventions() if against is None else against
    findings: list[Finding] = []
    required: list[bool] = []
    recommended: list[bool] = []
    values: list[bool] = []
    by_type: Counter[str] = Counter()
    ids = {(s.trace_id.lower(), s.span_id.lower()) for s in spans}
    outside = _outside_agents(spans, [span_type(s, conv) for s in spans], conv["callers"])
    for position, span in enumerate(spans):
        found, tally = lint_span(span, conv)
        findings += found
        required += tally.required.values()
        recommended += tally.recommended.values()
        values += tally.values.values()
        if tally.type is not None:
            by_type[tally.type] += 1
        if span.parent_id and (span.trace_id.lower(), span.parent_id.lower()) not in ids:
            findings.append(Finding("info", "orphan-span", "parent span is not in this export (incomplete trace)",
                                    span.name, span.span_id))
        if tally.type in conv["tools"] and position in outside:
            findings.append(Finding("info", "tool-outside-agent",
                                    "tool span has no agent or inference span above it", span.name, span.span_id))
    named = all(span.resource.get("service.name") for span in spans)
    if not named:
        findings.append(Finding("warning", "missing-service-name", "resource has no service.name"))
    complete = 0.0
    if required:
        required.append(named)
        complete = sum(required) / len(required)
        if recommended:
            complete = 0.6 * complete + 0.4 * sum(recommended) / len(recommended)
    asked = [*required, *recommended]
    return Report(len(spans), sum(by_type.values()), findings, _score(complete), _score(sum(values) / len(values)) if values else 0.0,
                  len(asked), asked.count(False), len(values), values.count(False), dict(by_type), conv["version"])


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
