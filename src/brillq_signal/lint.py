"""Checking spans against the OpenTelemetry GenAI semantic conventions."""

from __future__ import annotations

import difflib
import json
import math
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from typing import Any

from . import repair
from .content import problem
from .meaning import judge
from .otlp import KEEP, KINDS
from .rules import Conventions, conventions, followed, types_of
from .spans import CUT, Finding, Span, blank, counted, printable

# The form in which older instrumentations record each message, such as gen_ai.prompt.0.content.
NUMBERED_CONTENT = re.compile(r"gen_ai\.(prompt|completion)\.\d+\.")
# The names that belong to the conventions. An attribute of anybody else is left alone.
NAMESPACES = ("gen_ai.", "mcp.", "a2a.", "openai.", "aws.bedrock.")
# Recommended or required without a condition, although only the caller or the provider can give the value: a request
# without a temperature is complete, the formats of vectors are "requested ..., if specified", and not every provider
# counts cached tokens. When one of these is missing, the span is not at fault.
ONLY_WHEN_GIVEN = {"gen_ai.request.temperature", "gen_ai.request.top_p", "gen_ai.request.top_k", "gen_ai.request.max_tokens",
                   "gen_ai.request.stop_sequences", "gen_ai.request.presence_penalty", "gen_ai.request.frequency_penalty",
                   "gen_ai.request.encoding_formats", "gen_ai.retrieval.top_k",
                   "gen_ai.usage.cache_read.input_tokens", "gen_ai.usage.cache_creation.input_tokens",
                   "openai.response.system_fingerprint", "gen_ai.openai.response.system_fingerprint", "aws.bedrock.guardrail.id", "aws.bedrock.knowledge_base.id"}
OPERATION = "gen_ai.operation.name"
# Attributes that spans of any kind carry to belong to an agent or a conversation.
CONTEXT = ("gen_ai.agent.", "gen_ai.main_agent.", "gen_ai.conversation.")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _operation(attrs: dict[str, Any]) -> str:
    return _text(attrs.get(OPERATION)).lower()  # another letter case is a finding of its own


def _of_kind(types: dict[str, str], kind: str, otherwise: str) -> str:
    """The span type for this kind of span, or else the one for another kind."""
    return types.get(kind) or types.get(otherwise) or next(iter(types.values()))


def span_type(span: Span, against: Conventions | None = None) -> str | None:
    """The span type in the conventions, None for a span that is not about GenAI, or "unknown" when its
    attributes say that it is, but the operation is missing or is not a known one."""
    conv = against or followed(span.schema_url)
    attrs = span.attributes
    for method, types in conv["protocols"].items():
        if method in attrs:
            return _of_kind(types, span.kind, "client")
    operation = _operation(attrs)
    if not operation:
        about = any(key.startswith("gen_ai.") and not key.startswith(CONTEXT) for key in attrs)
        return "unknown" if about else None
    types = _types(operation, conv)
    return _of_kind(types, span.kind, "internal") if types else "unknown"


def _types(operation: str, conv: Conventions) -> dict[str, str] | None:
    """The span types of an operation by the kind of the span. A framework may name one after its own entrypoint, such
    as invoke_flow."""
    known: dict[str, dict[str, str]] = conv["operations"]
    return known.get(operation) or (known.get("invoke_*") if re.fullmatch(r"invoke_\w+", operation) else None)


def _meant(value: str, meta: dict[str, Any]) -> str | None:
    """The word of the list that stands in another letter case, or that has taken the place of this one."""
    right: dict[str, str] = {member.lower(): member for member in meta["members"]} | meta.get("earlier", {})
    return right.get(value.lower())


def _misspelt(operation: str, members: list[str]) -> str | None:
    """The operation that is meant by a word with a spelling mistake. "chat_completion" is none: it may be either."""
    plain = {re.sub("[^a-z]", "", member): member for member in members}
    like = difflib.get_close_matches(re.sub("[^a-z]", "", operation.lower()), plain, n=1, cutoff=0.85)
    return plain[like[0]] if like else None


def _fill(span: Span, template: str, conv: Conventions) -> tuple[str, bool]:
    """A name template with the values of the span, and whether all of them are known. What is not known is left out."""
    values = {key: span.attributes.get(repair.stand_in(key, span, conv) or key) for key in re.findall(r"\{(.+?)\}", template)}
    known = {key: str(value) for key, value in values.items() if value not in (None, "")}
    name = re.sub(r"( ?)\{(.+?)\}", lambda place: place[1] + known[place[2]] if place[2] in known else "", template)
    return name, known.keys() == values.keys()


def _expected_name(span: Span, templates: list[str], conv: Conventions) -> tuple[str, list[str]]:
    """The span name that the most specific template with known values gives, and the attributes that it is made of. When
    no template has them all, the name is the operation alone."""
    filled = [(*_fill(span, template, conv), re.findall(r"\{(.+?)\}", template)) for template in templates]
    name, _, parts = next((one for one in filled if one[1]), filled[-1] if filled else ("", False, []))
    return name, [part for part in parts if not blank(span.attributes.get(part)) or repair.stand_in(part, span, conv)]


def _name_is_free(span: Span, expected: str, kind_name: str, conv: Conventions) -> bool:
    """Whether another name is fine: an A2A request recorded on the HTTP or RPC span that carried it, an MCP span
    named after a target that no attribute gives, or a tool that adds its skill, resource or program to the name."""
    attrs = span.attributes
    if "a2a.method.name" in attrs and any(key.startswith(("http.", "rpc.")) for key in attrs):
        return True
    if expected == attrs.get("mcp.method.name"):
        return span.name.startswith(expected + " ")
    return kind_name in conv["tools"] and any(
        (span.name, True) == _fill(span, template, conv)
        for refinement in conv["refinements"].values() for template in refinement.get("name_templates", ()))


def _applies(rule: dict[str, Any], span: Span) -> bool | None:
    """Whether the condition of a requirement holds, or None when the span does not tell."""
    attrs, when = span.attributes, rule.get("when")
    if when is None:
        return None if rule["condition"] else True
    if ("operation" in when and not re.fullmatch(when["operation"], _operation(attrs))) or when.get("kind", span.kind).lower() != span.kind:
        return False
    if when.get("more"):  # the condition asks for something else too
        return None
    if "set" in when:
        return not blank(attrs.get(when["set"]))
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


def _check_value(key: str, span: Span, conv: Conventions) -> Iterator[tuple[str, str, str, str]]:
    """Level, code and message of everything there is to say about a recorded attribute, and how to put it right."""
    value, meta = span.attributes[key], conv["attributes"].get(key)
    if repair.came_later(key, conv):
        yield "info", "unknown-attribute", f"{key} is not in {conv['version']} of the conventions, and {conventions()['version']} has it", f"{repair.name_the_version()}, or leave it out"
    elif meta is None:
        close = None if NUMBERED_CONTENT.match(key) else conv.intended(key)
        instead = repair.renamed(key, close, span, conv) if close else repair.outdated(key, span, conv) if NUMBERED_CONTENT.match(key) else \
            "name it outside of what belongs to the conventions, such as my_app." + key.split(".", 1)[1]
        yield "warning" if close else "info", "unknown-attribute", f"{key} is not in the conventions", instead
    elif "deprecated" in meta:
        yield "warning", "deprecated-attribute", f"{key} is deprecated", repair.outdated(key, span, conv)
    else:
        expected, actual = types_of(meta["type"]), span.types.get(key)
        if expected and actual not in (None, "invalid", *expected):
            yield ("error", "wrong-type", f"{key} should be {'string' if meta['type'] == 'enum' else meta['type']}, found {actual}",
                   repair.typed(key, value, conv))
        schema = conv["content"].get(key)
        wrong = problem(value, schema) if schema else None
        if wrong:
            reason, instead = wrong
            yield "error", "wrong-content", f"{key} does not follow its JSON schema: {reason}", instead or f"record it like {repair.CONTENT.get(key, 'the schema in the conventions')}"
        elif schema and isinstance(value, str):  # "MUST be recorded as an AnyValue conforming to its JSON schema"
            form, name = ("object", "kvlistValue") if schema.get("type") == "object" else ("list", "arrayValue")
            yield "info", "content-as-text", f"{key} is JSON inside of a text, and the conventions want the structure itself", f'record the {form} itself, in OTLP JSON as "{name}"'
        members = meta.get("members")
        if members and isinstance(value, str) and value not in members:
            meant = _meant(value, meta)
            if meant:
                yield ("warning", "outdated-value" if meant.lower() != value.lower() else "enum-case", f"{key} is {value!r}; the conventions use {meant!r}",
                       f"record {json.dumps(meant)}")
            elif key == OPERATION and (like := _misspelt(value, members)):
                yield "warning", "unknown-operation", f"{key} {value!r} is not a known operation", f'record "{like}"'
            elif key != OPERATION or not _types(value, conv):  # "If one of them applies ...; otherwise, a custom value MAY be used"
                unasked = ", so nothing is asked of this span" if key == OPERATION else ""
                yield "info", "custom-value", f"{key} {value!r} is not one of the well-known values{unasked}", f"record one of them when it fits: {repair.one_of(members)}"
    if key in conv["private"] or (NUMBERED_CONTENT.match(key) and key.endswith(".content")):
        yield ("info", "content-captured", f"{key} records message content",
               "check that this is wanted; what turns it off is OTEL_INSTRUMENTATION_GENAI_CAPTURE_CONTENT=NO_CONTENT by the conventions, "
               "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT in many packages, or a setting of the framework")


def lint_span(span: Span, against: Conventions | None = None) -> tuple[list[Finding], Tally]:
    """Findings for one span, and what it has to show. Of a span with an unknown operation nothing is asked, because
    nothing says what it should carry; one without an operation misses that attribute."""
    conv = against or followed(span.schema_url)
    findings, tally = _lint_span(span, conv)
    told = {finding.attribute: finding.fix for finding in findings if finding.attribute in ("name", "kind", "status")}
    broken = []
    for finding in span.broken:
        key = finding.attribute
        tally.values[key] = False
        meta = conv["attributes"].get(key, {})
        if key in told:  # the conventions say more precisely what has to stand there
            finding = replace(finding, fix=told[key])
        elif span.types.get(key) == "invalid" and types_of(meta.get("type", "")) and "deprecated" not in meta and finding.fix not in (KEEP, CUT):
            finding = replace(finding, fix=repair.typed(key, span.attributes[key], conv))
        broken.append(finding)
    gone = told.keys() & {finding.attribute for finding in broken}
    return [*broken, *(finding for finding in findings if finding.attribute not in gone)], tally


def _lint_span(span: Span, conv: Conventions) -> tuple[list[Finding], Tally]:
    kind_name = span_type(span, conv)
    tally = Tally(kind_name)
    findings: list[Finding] = []
    attrs = span.attributes
    spec = conv["spans"].get(kind_name) or {}
    rules = dict(spec.get("attributes", {}))
    recorded = _text(attrs.get(repair.stand_in(conv.provider, span, conv) or conv.provider))
    provider = _meant(recorded, conv["attributes"][conv.provider]) or recorded.lower()
    for refinement in conv["refinements"].values():
        if refinement["span"] == kind_name and refinement.get("provider") == provider:
            rules.update(refinement["attributes"])

    broken = {finding.attribute for finding in span.broken}

    def add(level: str, code: str, message: str, attribute: str, fix: str) -> None:
        findings.append(Finding(level, code, message, span.name, span.span_id, attribute, fix))

    def ask(key: str, code: str, message: str) -> None:
        there = key in broken or not blank(attrs.get(key))  # what breaks the format is there and wrong
        (tally.recommended if code == "missing-recommended" else tally.required)[key] = there
        if not there:
            add("error" if code in ("missing-required", "missing-error-type") else "warning", code, message, key, repair.absent(key, rules.get(key, {}), span, conv))

    for key, value in attrs.items():
        # Names outside the conventions' own, such as server.port, are theirs on GenAI spans only.
        ours = key.startswith(NAMESPACES) or (kind_name is not None and key in conv["attributes"])
        if ours and value is not None:  # an attribute without a value counts as missing
            found = [Finding(level, code, message, span.name, span.span_id, key, fix) for level, code, message, fix in _check_value(key, span, conv)]
            tally.values[key] = key not in broken and all(finding.about != "wrong" for finding in found)
            findings += found
    for finding in judge(span, {key for key, right in tally.values.items() if right}, rules, spec, conv):
        findings.append(finding)
        if finding.about == "wrong":
            tally.values[finding.attribute] = False

    if kind_name is None:
        return findings, tally
    if span.dropped:
        add("info", "dropped-attributes", f"the SDK dropped {span.dropped} attribute{'s' * (span.dropped > 1)} of this span, and what is missing here may be among them",
            "droppedAttributesCount", "raise OTEL_SPAN_ATTRIBUTE_COUNT_LIMIT, or record fewer attributes")
    reason = attrs.get("error.type")
    if span.error:
        ask("error.type", "missing-error-type", "the span failed (status ERROR) but has no error.type")
    elif not blank(reason):
        add("warning", "status-not-error", "the span has an error.type, but its status is not ERROR", "status",
            'set the status to ERROR, in OTLP JSON "status": {"code": 2}, or leave error.type out when nothing failed')
    if span.ok:
        add("warning", "status-ok", "the status is OK; the conventions leave it unset when nothing failed", "status", 'do not set it, in OTLP JSON "status": {}')
    tally.values["status"] = span.error or (blank(reason) and not span.ok)
    if kind_name == "unknown":
        if not _operation(attrs):
            ask(OPERATION, "missing-required", f"{OPERATION} is required on GenAI spans")
        return findings, tally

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
    # An agent, a model or a memory in the same process may be an internal span where the conventions say so, but the
    # models of the providers in their list all answer from another one.
    same_process = spec.get("same_process") and (_operation(attrs) == "invoke_agent" or provider not in conv["attributes"][conv.provider]["members"])
    tally.values["kind"] = span.kind == spec["kind"] or bool(same_process and span.kind == "internal")
    if not tally.values["kind"]:
        number = next(number for number, name in KINDS.items() if name == spec["kind"])
        add("warning", "span-kind", f"span kind is {span.kind}; {kind_name} spans should be {spec['kind']}", "kind", f'start the span as {spec["kind"]}, in OTLP JSON "kind": {number}')
    word = _meant(_text(attrs.get(OPERATION)), conv["attributes"][OPERATION])
    right_name, parts = _expected_name(replace(span, attributes={**attrs, OPERATION: word}) if word else span, templates, conv)
    tally.values["name"] = not right_name or span.name == right_name or _name_is_free(span, right_name, kind_name, conv)
    if not tally.values["name"]:
        add("warning", "span-name", f"span name should be {right_name!r}", "name", f"name it {json.dumps(right_name, ensure_ascii=False)}, after {' and '.join(parts)}")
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
    version: str  # of the conventions, or several with "and" between them when the spans follow different ones
    checked: list[tuple[list[Finding], Tally]] = field(default_factory=list, repr=False)  # the same for each span, in their order

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.level == "warning"]

    def beyond(self, other: Report) -> list[Finding]:
        """The errors and warnings that another report on the same spans does not have. For spans that are right by one
        version of the conventions this is what has to change before they are right by this one."""
        return [finding for (found, _), (known, _) in zip(self.checked, other.checked, strict=True) for finding in found
                if finding.level != "info" and (finding.code, finding.attribute) not in {(f.code, f.attribute) for f in known}]

    def summary(self) -> dict[str, Any]:
        codes = Counter(f"{f.level}:{f.code}" for f in self.findings)
        return {"spans": self.spans, "genai_spans": self.genai_spans,
                "completeness": self.completeness, "asked": self.asked, "missing": self.missing,
                "correctness": self.correctness, "values": self.values, "wrong": self.wrong,
                "errors": len(self.errors), "warnings": len(self.warnings), "by_type": self.by_type,
                "findings_by_code": dict(codes.most_common())}

    def scores(self) -> list[str]:
        """Both scores in words."""
        return [f"completeness {self.completeness:g}/100: {self.missing} of the {self.asked} attributes that the conventions ask for {'is' if self.missing == 1 else 'are'} missing",
                f"correctness {self.correctness:g}/100: {self.wrong} of the {self.values} recorded values {'is' if self.wrong == 1 else 'are'} wrong"]

    def to_dict(self) -> dict[str, Any]:
        return {**self.summary(), "conventions": self.version,
                "findings": [f.to_dict() for f in self.findings]}

    def to_text(self, notes: bool = False) -> str:
        """What the command line prints: the counts, both scores and the errors and warnings, each with its repair."""
        counts = {"span": self.spans, "GenAI span": self.genai_spans, "error": len(self.errors), "warning": len(self.warnings)}
        return "\n".join([
            ", ".join(counted(count, name) for name, count in counts.items()) + f" (conventions {self.version}).",
            *self.scores(),
            *(f"  {name}: {count}" + (", without an operation that the conventions know" if name == "unknown" else "") for name, count in sorted(self.by_type.items())),
            *(str(finding) for finding in self.findings if notes or finding.level != "info")])

    def __str__(self) -> str:
        return self.to_text()

    def to_markdown(self) -> str:
        lines = [f"**GenAI telemetry: completeness {self.completeness:g}/100, correctness {self.correctness:g}/100** "
                 f"({counted(self.genai_spans, 'GenAI span')} of {self.spans}; {counted(len(self.errors), 'error')}, {counted(len(self.warnings), 'warning')}; "
                 f"conventions {self.version})", "", *(f"- {score}" for score in self.scores()), "",
                 "| About | Level | Finding | Count | Example | What to do |", "|---|---|---|---|---|---|"]
        groups: dict[tuple[str, str, str], list[Finding]] = {}
        for finding in self.findings:
            groups.setdefault((finding.about, finding.level, finding.code), []).append(finding)
        order = ("missing", "wrong", "note", "error", "warning", "info")
        for (about, level, code), items in sorted(groups.items(), key=lambda kv: (order.index(kv[0][0]), order.index(kv[0][1]), -len(kv[1]))):
            example = items[0]
            cells = [printable(text).replace("&", "&amp;").replace("<", "&lt;").replace("|", "\\|") for text in (
                f"{example.span}: {example.message}" if example.span else example.message, example.fix)]
            lines.append(f"| {about} | {level} | {code} | {len(items)} | {' | '.join(cells)} |")
        return "\n".join(lines)


def _parents(spans: list[Span]) -> list[int | None]:
    """For each span the position of its parent, or None when it has none or when the export does not hold it."""
    # Span ids are unique within a trace only, and OTLP does not fix the letter case of their digits.
    at = {(s.trace_id.lower(), s.span_id.lower()): i for i, s in enumerate(spans) if s.span_id}
    return [at.get((s.trace_id.lower(), s.parent_id.lower())) if s.parent_id else None for s in spans]


def _broken_tree(spans: list[Span], parents: list[int | None]) -> Iterator[tuple[int, str, str, str]]:
    """What is wrong with the ids: the position of the span, the field, what is wrong, and how to put it right."""
    first: dict[tuple[str, str], Span] = {}
    for position, span in enumerate(spans):
        # "A unique identifier for a span within a trace". The same span may arrive twice, and then it starts at the same time.
        other = first.setdefault((span.trace_id.lower(), span.span_id.lower()), span)
        if span.span_id and other.start != span.start:
            yield position, "spanId", "another span of this trace, which started at another time, has the same id", "give each span 8 random bytes as its own id"
    walks = [0] * len(spans)  # the number of the walk up the tree that came to a span first
    for start in range(len(spans)):
        node: int | None = start
        while node is not None and not walks[node]:
            walks[node] = start + 1
            node = parents[node]
        if node is not None and walks[node] == start + 1:  # back at a span of the same walk
            yield node, "parentSpanId", "its parents lead back to the span itself", "write the id of the span that started this one, and leave it empty for the first span of a trace"


def _outside_agents(spans: list[Span], parents: list[int | None], callers: list[bool]) -> set[int]:
    """Positions of the spans with a complete line of ancestors, none of which is an agent or inference span."""
    outside: dict[int, bool] = {}  # also the answer for the ancestors of a span, so that each is looked at once
    for start in range(len(spans)):
        line: list[int] = []
        node: int | None = start
        verdict = True
        on_line: set[int] = set()
        while node is not None and node not in outside:
            line.append(node)
            on_line.add(node)
            above = parents[node]
            if (spans[node].parent_id and above is None) or above in on_line:
                verdict = False  # the export does not hold the whole line, or it is a circle
                node = None
            elif above is not None and callers[above]:
                verdict = False
                node = None
            else:
                node = above
        if node is not None:
            verdict = outside[node]
        for i in line:
            outside[i] = verdict
    return {i for i, verdict in outside.items() if verdict}


def _name_of_service(span: Span) -> str:
    """The name of the service, without the stand-in of the SDKs: "If the value was not specified, SDKs MUST fallback to
    `unknown_service:` concatenated with" the name of the program."""
    return re.sub("^unknown_service.*", "", _text(span.resource.get("service.name"))).strip()


def _score(share: float) -> float:
    """From 0 to 100 with one decimal, rounded down, so that 100 means that nothing is missing or wrong."""
    return math.floor(1000 * share + 1e-6) / 10


def lint(spans: list[Span], against: Conventions | None = None) -> Report:
    """Check a set of spans (one or more traces). Completeness counts 60% for required and 40% for recommended
    attributes, or the required ones alone when nothing is recommended for the spans; correctness is the share of
    recorded values that hold. Both are 0 when there is nothing to judge. Without ``against`` each span is checked
    against the version that its instrumentation names as its schema_url, when the package has it, and otherwise against
    the latest release in the package."""
    by = [against or followed(span.schema_url) for span in spans]
    checked = [lint_span(span, conv) for span, conv in zip(spans, by, strict=True)]
    parents, types = _parents(spans), [tally.type for _, tally in checked]
    for position, name, message, fix in _broken_tree(spans, parents):
        span, (found, tally) = spans[position], checked[position]
        found.append(Finding("error", "broken-tree", message, span.name, span.span_id, name, fix))
        tally.values[name] = False
    outside = _outside_agents(spans, parents, [name in conv["callers"] for name, conv in zip(types, by, strict=True)])
    for position, (span, (found, tally), conv) in enumerate(zip(spans, checked, by, strict=True)):
        if span.parent_id and parents[position] is None:
            found.append(Finding("info", "orphan-span", "parent span is not in this export (incomplete trace)", span.name, span.span_id, "parentSpanId",
                                 "export the whole trace, and pass the context on to every service and thread"))
        if tally.type in conv["tools"] and position in outside:
            found.append(Finding("info", "tool-outside-agent", "tool span has no agent or inference span above it", span.name, span.span_id, "parentSpanId",
                                 "start it while the span of the agent or of the model is the current one"))
    findings = [finding for found, _ in checked for finding in found]
    required = [there for _, tally in checked for there in tally.required.values()]
    recommended = [there for _, tally in checked for there in tally.recommended.values()]
    values = [right for _, tally in checked for right in tally.values.values()]
    by_type = Counter(name for name in types if name is not None)
    named = all(_name_of_service(span) for span in spans)
    if not named:
        findings.append(Finding("warning", "missing-service-name", "resource has no service.name", attribute="service.name",
                                fix="set OTEL_SERVICE_NAME, or service.name in the resource of the tracer provider"))
    complete = 0.0
    if required:
        required.append(named)
        complete = sum(required) / len(required)
        if recommended:
            complete = 0.6 * complete + 0.4 * sum(recommended) / len(recommended)
    asked = [*required, *recommended]
    used = Counter(conv["version"] for name, conv in zip(types, by, strict=True) if name is not None) or [(against or conventions())["version"]]
    return Report(len(spans), by_type.total(), findings, _score(complete), _score(sum(values) / len(values)) if values else 0.0,
                  len(asked), asked.count(False), len(values), values.count(False), dict(by_type), " and ".join(sorted(used)), checked)
