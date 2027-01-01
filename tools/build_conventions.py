"""Build the data of brillQ Signal from a version of the OpenTelemetry GenAI semantic conventions.

Usage (development only, needs PyYAML and git):

    python tools/build_conventions.py                               # the release that the package carries
    python tools/build_conventions.py --ref main --to next.json     # any other tag, branch or commit
    python tools/build_conventions.py --ref v1.40.0 --to older.json # a version of the general conventions, v1.28.0 to v1.41.1
    python tools/build_conventions.py --earlier                     # all of those, for the package

The output lists every attribute (type, stability, enum members, an example, deprecation and replacement), every span
type (kind, name templates, and the requirement level of each attribute after resolving attribute groups), the span type
of every operation, and the JSON schemas of the attributes that hold messages, tools and documents. What a note says
about the value itself is there too: the total that a number is a part of, and values that are not to be recorded.

What differs between versions stands in this output and not in the library. Some of it is written for people only, such
as the condition "If `server.address` is set." or the operations that belong to a span type. The tables below say how
it is read. Where a version says something that they do not cover, it is an open point: the output leaves it out, the
command names it and ends with exit code 1.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import yaml

FORMAT = 1  # what the library expects in the file; a change here needs the same change in rules.py
BUNDLED = "v0.1.0"
SOURCE = "open-telemetry/semantic-conventions-genai"
GENERAL = "open-telemetry/semantic-conventions"  # the spans of GenAI stood here before they got a repository of their own
PACKAGE = Path(__file__).resolve().parent.parent / "src" / "brillq_signal" / "conventions.json"
# The versions before it that the package has too, the latest first. A release that is no longer BUNDLED goes to the front.
BEFORE = ("v1.41.1", "v1.41.0", "v1.40.0", "v1.39.0", "v1.38.0", "v1.37.0", "v1.36.0", "v1.35.0", "v1.34.0", "v1.33.0",
          "v1.32.0", "v1.31.0", "v1.30.0", "v1.29.0", "v1.28.0")
EARLIER = PACKAGE.with_name("earlier.json")
OUTDATED = ("gen-ai", "openai", "mcp")  # folders of the general conventions that list names of earlier versions

# Attributes of the general conventions that GenAI spans carry.
CORE: dict[str, dict[str, Any]] = {
    "server.address": {"type": "string", "brief": "Server domain name, IP address or Unix domain socket name.", "example": "api.example.com"},
    "server.port": {"type": "int", "brief": "Server port number.", "example": 443},
    "error.type": {"type": "string", "brief": "Describes a class of error the operation ended with.", "example": "timeout"},
    "network.transport": {"type": "enum", "brief": "Transport protocol.", "members": ["tcp", "udp", "pipe", "unix", "quic"],
                          "earlier": {"stdio": "pipe"}},  # the conventions for MCP ask for "pipe" there
    "network.protocol.name": {"type": "string", "brief": "Application layer protocol.", "example": "http"},
    "network.protocol.version": {"type": "string", "brief": "Version of the protocol.", "example": "2"},
    "url.full": {"type": "string", "brief": "Absolute URL.", "uri": True},
    "http.response.status_code": {"type": "int", "brief": "HTTP response status code.", "example": 200},
    "rpc.status_code": {"type": "string", "brief": "Status code of the RPC.", "example": "-32602"},
    "rpc.response.status_code": {"type": "string", "brief": "Status code of the RPC.", "deprecated": {"replacement": "rpc.status_code"}},
    "jsonrpc.request.id": {"type": "string", "brief": "JSON-RPC request id.", "example": "10"},
    "jsonrpc.protocol.version": {"type": "string", "brief": "JSON-RPC protocol version.", "example": "2.0"},
    "client.address": {"type": "string", "brief": "Client address.", "example": "10.1.2.80"},
    "client.port": {"type": "int", "brief": "Client port.", "example": 65123},
}

# Attributes that the conventions carry on under another name, while the list of outdated names only says that they
# were moved or that they are gone.
MOVED = {"gen_ai.usage.cache_creation.input_tokens": "gen_ai.usage.cache_write.input_tokens",
         "gen_ai.workflow.name": "gen_ai.agent.name",
         "openai.request.service_tier": "gen_ai.request.service_tier",
         "openai.response.service_tier": "gen_ai.response.service_tier"}

# Values that are written in another way in the attribute that replaces an outdated one. Where the lists of outdated
# names say so themselves, it stands in the output without an entry here.
CHANGED = {"gen_ai.system": {"xai": "x_ai", "mistral_ai": "mistral", "az.ai.inference": "azure.ai.inference", "az.ai.openai": "azure.ai.openai"},
           "gen_ai.openai.request.response_format": {"json_object": "json", "json_schema": "json"}}

# The operations that are recorded on each type of span. Types and operations were renamed before, and more of that is
# under way, so both the old and the coming names are here.
MODEL = ("chat", "generate_content", "text_completion", "complete_text")
REALTIME = ("realtime_inference", "generate_realtime")
SPEECH = ("user_speech", "capture_speech")
EMBEDDINGS = ("embeddings", "embed")
RETRIEVAL = ("retrieval", "retrieve")
MEMORY = ("search_memory", "create_memory", "update_memory", "upsert_memory", "delete_memory", "create_memory_store", "delete_memory_store")
AGENT = ("invoke_agent", "invoke_workflow", "invoke_runner")
TOOL = ("execute_tool", "call_tool")
OPERATIONS = {
    "gen_ai.client": MODEL + EMBEDDINGS, "gen_ai.inference.client": MODEL, "gen_ai.client.inference": MODEL,
    "gen_ai.realtime_inference.client": REALTIME, "gen_ai.client.realtime_inference": REALTIME,
    "gen_ai.user_speech.internal": SPEECH, "gen_ai.user_speech": SPEECH,
    "gen_ai.embeddings.client": EMBEDDINGS, "gen_ai.client.embeddings": EMBEDDINGS, "gen_ai.client.embedding": EMBEDDINGS,
    "gen_ai.retrieval.client": RETRIEVAL, "gen_ai.client.retrieval": RETRIEVAL, "gen_ai.retrieval": RETRIEVAL,
    "gen_ai.fetch_response.client": ("fetch_response",), "gen_ai.client.fetch_response": ("fetch_response",),
    "gen_ai.client.response.fetch": ("fetch_response",),
    "gen_ai.memory.client": MEMORY, "gen_ai.client.memory": MEMORY,
    "gen_ai.create_agent.client": ("create_agent",), "gen_ai.client.agent.management": ("create_agent",),
    "gen_ai.invoke_agent.client": ("invoke_agent",), "gen_ai.client.invoke_agent": ("invoke_agent",), "gen_ai.client.agent.invocation": ("invoke_agent",),
    "gen_ai.invoke_agent.internal": AGENT, "gen_ai.agent.invocation": AGENT, "gen_ai.invoke_workflow.internal": ("invoke_workflow",),
    "gen_ai.plan.internal": ("plan",), "gen_ai.agent.planning": ("plan",),
    "gen_ai.execute_tool.internal": TOOL, "gen_ai.execute_tool": TOOL, "gen_ai.tool.call": TOOL,
}
PROTOCOLS = {f"{protocol}.{side}{more}": f"{protocol}.method.name"
             for protocol in ("mcp", "a2a") for side in ("client", "server") for more in ("", ".operation")}

# Conditions of a requirement that a span answers, and what the library looks at.
URI_REQUESTS = ["resources/read", "resources/subscribe", "resources/unsubscribe"]
CONDITIONS: tuple[tuple[str, dict[str, Any]], ...] = (
    (r"(?:if|when) `(?P<set>[a-z0-9_.]+)` is set", {}),
    (r"when span kind is `(?P<kind>\w+)`", {}),
    (r"when `gen_ai\.operation\.name` is `(?P<operation>\w+)`", {}),
    (r"when `gen_ai\.operation\.name` is `(?P<operation>\w+)`, .+", {"more": True}),
    (r"if the request was a streaming request", {"true": "gen_ai.request.stream"}),
    (r"if and only if the request is streaming\. if unset, the request is assumed to be non-streaming", {"set": "gen_ai.response.time_to_first_chunk"}),
    (r"if (?:and only if )?the operation (?:fails|ended in an error)", {"failed": True}),
    (r"if the tool call failed or its result object indicates an error", {"failed": True}),
    (r"when operation is related to a specific tool", {"methods": ["tools/call"]}),
    (r"should be set to `(?P<value>execute_tool)` when the operation describes a tool call and should not be set otherwise", {"methods": ["tools/call"], "only": True}),
    (r"when operation is related to a specific prompt", {"methods": ["prompts/get"]}),
    (r"when the client executes a request type that includes a resource uri parameter", {"methods": URI_REQUESTS}),
)
# Conditions that speak of an attribute or of an error and still depend on what only the instrumentation knows.
NOT_ANSWERED = {
    "when `gen_ai.prompt.name` is set and a version is available", "when it's not `2.0`", "when the a2a request `tenant` field is set",
    "if `server.address` is set and the port is present in `:authority`", "if response contains an error code",
    "when readily available from the instrumented library api or state, including when the transfer attempt fails",
}

# Attributes that hold what people, models and documents said, so a trace with one of them records a conversation.
PRIVATE = {"gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions", "gen_ai.tool.call.arguments",
           "gen_ai.tool.call.result", "gen_ai.prompt.variables", "gen_ai.retrieval.documents", "gen_ai.retrieval.query.text",
           "gen_ai.memory.records", "gen_ai.memory.query.text", "gen_ai.prompt", "gen_ai.completion"}
# The conventions warn of these too, but they come from whoever wrote the tools.
WRITTEN_BEFOREHAND = {"gen_ai.tool.description", "gen_ai.tool.definitions", "gen_ai.skill.description", "gen_ai.skill.source.uri"}
WARNING = re.compile(r"(?:may|likely to) contain sensitive information")

# What the older versions say in their documents and not in the model: the name of a span, and the provider that it is for.
NAMED = "**Span name** SHOULD be `{gen_ai.operation.name} {gen_ai.request.model}`."
DOCUMENTS = {
    "trace.gen_ai.client": NAMED, "span.gen_ai.client": NAMED + " **Span kind** SHOULD be `CLIENT` and MAY be set to `INTERNAL`",
    "trace.gen_ai.openai.client": "MUST be set to `openai`", "span.gen_ai.openai.client": "MUST be set to `openai`",
    "trace.gen_ai.az.ai.inference.client": "MUST be set to `az.ai.inference`", "span.gen_ai.az.ai.inference.client": "MUST be set to `az.ai.inference`",
    "span.aws.bedrock.client": "MUST be set to `aws.bedrock`",
}

# Up to v1.32.0 one type of span stood for texts and for embeddings: "Many of these attributes only apply to specific GenAI operations."
TEXT_ONLY = {"gen_ai.response.id", "gen_ai.response.finish_reasons", "gen_ai.usage.output_tokens"}

# What a note says about the value of its attribute.
PART = re.compile(r"The value SHOULD be included in `([^`]+)`(?: and in `([^`]+)`)?\.")
NEVER = re.compile(r"SHOULD NOT set it to `(true|false)`")
STATED = re.compile(r"(?:`[a-z0-9_.]+`|, it) (?:MUST|SHOULD) be set to `([^`]+)`(?: for all operations [^.]+)?\.$")
NO_USAGE = "SHOULD NOT report token usage (as attributes or metrics) for this operation"

WORDS = {"$schema", "title", "description", "default", "examples", "deprecated", "format"}  # they do not decide anything
CHECKED = {"type", "$ref", "anyOf", "properties", "required", "additionalProperties", "const", "enum", "items", "$defs", "not"}


def _without_words(schema: Any, names: bool = False) -> Any:
    """The schema without the parts that are only read by people. Below "properties" and "$defs" the keys are names."""
    if isinstance(schema, list):
        return [_without_words(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    if not names and len(schema.get("oneOf", ())) == 1:  # one of one is that one
        schema = {**{key: value for key, value in schema.items() if key != "oneOf"}, **schema["oneOf"][0]}
    return {key: _without_words(value, key in ("properties", "$defs")) for key, value in schema.items()
            if names or key not in WORDS}


def _keywords(schema: Any, names: bool = False) -> set[str]:
    if isinstance(schema, list):
        return set().union(*map(_keywords, schema))
    if not isinstance(schema, dict):
        return set()
    return set().union(() if names else schema, *(_keywords(value, key in ("properties", "$defs")) for key, value in schema.items()))


def _line(text: Any) -> str:
    return " ".join(str(text or "").split())


def _example(raw: Any, kind: str) -> Any:
    """The first example, when it is short enough to be told in a sentence."""
    first = raw[0] if isinstance(raw, list) and raw else raw
    if kind.endswith("[]") and first is not None and not isinstance(first, list):
        first = [first]
    return first if kind != "any" and len(json.dumps(first)) < 50 else None


def _type(raw: Any) -> tuple[str, list[str] | None]:
    if isinstance(raw, dict) and "members" in raw:
        return "enum", [str(m.get("value")) for m in raw["members"]]
    return str(raw), None


def _later_values(attribute: dict[str, Any]) -> dict[str, str]:
    """The outdated values of an attribute, each with the one that takes its place."""
    out = {}
    for member in attribute["type"]["members"]:
        said = member.get("deprecated")
        later = said.get("renamed_to") if isinstance(said, dict) else re.sub(r"^(?:Use|Replaced by) '?([\w.]+\w).*", r"\1", said or "")
        if later:
            out[str(member["value"])] = str(later)
    return out


def _replacement(deprecated: Any, pattern: str, brief: str = "") -> str | None:
    """The attribute to use instead: the renamed_to field, or a name in the text."""
    if isinstance(deprecated, dict) and deprecated.get("renamed_to"):
        return str(deprecated["renamed_to"])
    match = re.search(pattern, json.dumps(deprecated) + " " + brief)
    return match.group(1) if match else None


def _names(span: dict[str, Any]) -> list[str]:
    """The templates for the name of a span, the most specific one first: as a list, or out of the sentences."""
    name = span.get("name") or {}
    found = list(name.get("templates") or re.findall(r"SHOULD (?:be|follow the format)\s+`([^`]+)`", name.get("note", "")))
    out = []
    for template in found:
        subjects = ("{gen_ai.tool.name}", "{gen_ai.prompt.name}") if "{target}" in template else ("",)
        out += [template.replace("{target}", subject) for subject in subjects]
    return out


def _as_today(groups: list[dict[str, Any]]) -> dict[str, Any]:
    """The groups of a file of the general conventions, where everything was a group, in the layout of today."""
    out: dict[str, list[Any]] = {"attributes": [], "attribute_groups": [], "spans": [], "span_refinements": []}
    ids = [group["id"] for group in groups]
    for group in groups:
        name = re.sub(r"^(?:span|trace)\.", "", group["id"])
        text = f"{group.get('note', '')} {group.get('brief', '')} {DOCUMENTS.get(group['id'], '')}"
        items = [{"ref_group": group["extends"]}] if "extends" in group else []
        for item in group.get("attributes") or []:
            schema = re.search(r"JSON schema\]\(/(docs/gen-ai/[\w-]+\.json)\)", str(item.get("note")), re.I)
            items.append({**item, "annotations": {"type": {"json_schema": schema[1]}}} if schema else item)
        out["attributes"] += [{**item, "key": item["id"]} for item in items if "id" in item]
        out["attribute_groups"].append({"id": group["id"], "attributes": items})
        if "MUST be set to `" in text and "extends" in group:
            base = "gen_ai.inference.client" if "span.gen_ai.inference.client" in ids else "gen_ai.client"
            out["span_refinements"].append({"id": name, "ref": base, "note": text, "attributes": items})
        elif name in OPERATIONS or name in PROTOCOLS:
            templates = re.findall(r"(?:span name\*{0,2}|, it) SHOULD (?:be|follow the format)\s+`([^`]+)`", text, re.I)
            out["spans"].append({"type": name, "kind": group.get("span_kind", "client"), "brief": group.get("brief"), "note": text,
                                 "name": {"templates": templates}, "attributes": items})
    return out


def _files(folder: Path) -> list[dict[str, Any]]:
    """What the files of a version say, in the layout of today."""
    if (folder / "model/manifest.yaml").exists():
        return [yaml.safe_load(path.read_text(encoding="utf-8")) or {} for path in sorted((folder / "model").glob("*/*.yaml"))]
    paths = [path for name in OUTDATED for path in sorted((folder / "model" / name).glob("*.yaml"))]
    found = [_as_today(yaml.safe_load(path.read_text(encoding="utf-8"))["groups"]) for path in (*paths, folder / "model/aws/registry.yaml")]
    found[-1]["attributes"] = [item for item in found[-1]["attributes"] if item["key"].startswith("aws.bedrock.")]
    return found


class Build:
    """One version of the conventions as data, and the points that the tables of this file do not cover."""

    def __init__(self, folder: Path, ref: str, outdated: list[str], before: dict[str, Any]) -> None:
        """``folder`` is a checkout of the conventions at ``ref``, ``outdated`` the texts of the lists of earlier names,
        and ``before`` the attributes that the package carries."""
        self.open: list[str] = []
        self.attributes: dict[str, dict[str, Any]] = {}
        self.content: dict[str, Any] = {}
        self.no_usage: set[str] = set()  # operations whose spans do not tell token counts
        self.entrypoints: dict[str, str] = {}  # the type of span for invoke_ with the name that a framework gives its entrypoint
        groups: dict[str, list[Any]] = {}
        spans: dict[str, dict[str, Any]] = {}
        refinements: dict[str, dict[str, Any]] = {}
        manifest = folder / "model/manifest.yaml"
        address = yaml.safe_load(manifest.read_text(encoding="utf-8"))["schema_url"] if manifest.exists() else f"https://opentelemetry.io/schemas/{ref[1:]}"
        for data in _files(folder):
            for attribute in data.get("attributes") or []:
                self._attribute(folder, attribute)
            groups |= {group["id"]: group.get("attributes", []) for group in data.get("attribute_groups") or []}
            spans |= {span["type"]: span for span in data.get("spans") or []}
            refinements |= {refinement["id"]: refinement for refinement in data.get("span_refinements") or []}
        for text in outdated:
            self._earlier_names(yaml.safe_load(text))
        used = {item.get("ref") for items in groups.values() for item in items}
        for key, value in CORE.items():
            if "deprecated" in value and not manifest.exists():  # in the general conventions of its time it was not
                value = {part: said for part, said in value.items() if part != "deprecated"} if key in used else {}
            if value:
                self.attributes.setdefault(key, {**value, "stability": "stable"})
        for entry in [entry["deprecated"] for entry in self.attributes.values() if "deprecated" in entry] * 2:
            later = self.attributes.get(entry.get("replacement", ""), {}).get("deprecated", {})
            entry.update({"replacement": later["replacement"]} if "replacement" in later else {})  # what took its place is outdated too
        self.open += [f"{key} is gone, and nothing says what replaces it" for key in before.keys() - self.attributes.keys()]
        self.groups = groups
        types = {name: self._span(name, span) for name, span in spans.items()}
        if "gen_ai.client" in types:
            for key in TEXT_ONLY:
                types["gen_ai.client"]["attributes"][key]["when"] = {"operation": "(?!embeddings).*"}
        if "gen_ai.invoke_agent.client" in types and "gen_ai.invoke_agent.internal" not in types:
            # Up to v1.40.0 one type of span stood for all agents. What is different in the same process stands there since v1.38.0.
            types["gen_ai.invoke_agent.client"]["same_process"] = True
            types["gen_ai.invoke_agent.client"]["attributes"]["server.address"]["when"] = {"kind": "client"}
        operations, protocols = self._operations(types)
        version = re.search(r"/(\d+\.\d+\.\d+)(-unreleased)?[^/]*$", address)
        if version is None:
            self.open.append(f"the address of the schema names no version: {address}")
        self.data = {
            "version": f"v{version[1]}{version[2] or ''}" if version else "unknown",
            "schema_url": address,
            "attributes": dict(sorted(self.attributes.items())),
            "operations": operations,
            "protocols": protocols,
            # Spans of tools, and the spans that one expects somewhere above them.
            "tools": sorted({name for name in types if OPERATIONS.get(name) == TOOL}),
            "callers": sorted({name for name in types if {*MODEL, *AGENT} & {*OPERATIONS.get(name, ())}}),
            "spans": types,
            "refinements": {name: self._refinement(name, refinement, types) for name, refinement in refinements.items()},
            "content": self.content,
            "private": sorted(PRIVATE & self.attributes.keys()),
        }

    def _attribute(self, folder: Path, attribute: dict[str, Any]) -> None:
        key = attribute["key"]
        kind, members = _type(attribute.get("type"))
        note = _line(attribute.get("note"))
        brief = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", _line(attribute.get("brief")))  # without the address of a link
        entry: dict[str, Any] = {"type": kind, "brief": brief, "stability": attribute.get("stability", "development")}
        if members:
            entry["members"] = members
            # v1.35.0 and v1.36.0 call the first one outdated and still ask for it on the spans of Azure, and they list the other one twice.
            earlier = {old: value for old, value in _later_values(attribute).items() if old not in ("az.ai.inference", "azure.ai.openai")}
            if earlier:
                entry |= {"members": [member for member in members if member not in earlier], "earlier": earlier}
        example = _example(attribute.get("examples"), kind)
        if example is not None and not attribute.get("deprecated"):
            entry["example"] = example
        whole = PART.search(note)
        if whole:
            entry["part_of"] = [name for name in whole.groups() if name]
        if NEVER.search(note):
            entry["never"] = [word == "true" for word in NEVER.findall(note)]
        if brief.startswith("An absolute URI"):
            entry["uri"] = True
        if key == "gen_ai.operation.name":
            self.no_usage = {str(member["value"]) for member in attribute["type"]["members"] if NO_USAGE in _line(member.get("note"))}
        if attribute.get("deprecated"):
            instead = _replacement(attribute["deprecated"], r"`([a-z0-9_.]+)`")
            entry["deprecated"] = {"replacement": instead} if instead else {}
        self.attributes[key] = entry
        if WARNING.search(note) and key not in PRIVATE | WRITTEN_BEFOREHAND:
            self.open.append(f"{key} may hold sensitive information, and nothing says whether it records a conversation")
        name = ((attribute.get("annotations") or {}).get("type") or {}).get("json_schema")
        schema = _without_words(json.loads((folder / name).read_text(encoding="utf-8"))) if name else {}
        if schema.keys() & {"properties", "items", "anyOf"}:  # the others only ask for an object
            self.content[key] = schema
            for word in sorted(_keywords(schema) - CHECKED):
                self.open.append(f"the JSON schema of {key} uses {word!r}, which the library does not check")

    def _earlier_names(self, registry: dict[str, Any]) -> None:
        for group in registry.get("groups", []):
            for attribute in group.get("attributes") or []:
                key = attribute.get("id")
                if key is None or key in self.attributes:
                    continue
                brief, (kind, members) = _line(attribute.get("brief")), _type(attribute.get("type"))
                replacement = _replacement(attribute.get("deprecated", {}), r"(?:Replaced by|use|Use) `([a-z0-9_.]+)`", brief) or MOVED.get(key)
                self.attributes[key] = {"type": kind, "brief": brief, "stability": "deprecated", "deprecated": {"replacement": replacement} if replacement else {}}
                known = self.attributes.get(str(replacement), {}).get("members")
                if members and known:  # the names of the values may have changed along with the name of the attribute
                    values = _later_values(attribute) | {old: value for old, value in CHANGED.get(key, {}).items() if value in known}
                    self.attributes[key]["deprecated"] |= {"values": values} if values else {}
                    spelt = {old: value for old, value in values.items() if old not in known}
                    if spelt:
                        self.attributes[str(replacement)].setdefault("earlier", {}).update(spelt)
                    self.open += [f"{replacement} has no value for {old!r} of {key}" for old in members if values.get(old, old) not in known]

    def _rule(self, raw: Any, where: str) -> dict[str, Any]:
        if raw is None or isinstance(raw, str):
            return {"level": raw or "recommended", "condition": ""}
        level = next(iter(raw))
        rule: dict[str, Any] = {"level": level, "condition": str(raw[level]).strip()}
        words = " ".join(rule["condition"].lower().split()).removesuffix(".")
        for pattern, meaning in CONDITIONS:
            match = re.fullmatch(pattern, words)
            if match:
                rule["when"] = {**match.groupdict(), **meaning}
                if "value" in rule["when"]:
                    rule["value"] = rule["when"].pop("value")
                return rule
        if level in ("recommended", "conditionally_required") and re.search(r"`|error|fail", words) and words not in NOT_ANSWERED:
            self.open.append(f"the condition of {where} is not read: {rule['condition']}")
        return rule

    def _rules(self, items: list[Any], where: str) -> dict[str, dict[str, Any]]:
        """The attributes of a span with their requirement level, groups resolved. A later entry replaces an earlier one.
        Where a note says which value an attribute has on these spans, the rule holds that too."""
        out: dict[str, Any] = {}
        stated: dict[str, str] = {}
        seen: set[str] = set()

        def resolve(items: list[Any]) -> None:
            for item in items:
                group = item.get("ref_group")
                if group is not None:
                    if group not in seen:
                        seen.add(group)
                        resolve(self.groups.get(group, []))
                    continue
                key = item.get("ref") or item.get("key")
                if key and (key not in out or "requirement_level" in item):
                    out[key] = item.get("requirement_level")
                value = STATED.search(_line(item.get("note")))
                if key and value:
                    stated[key] = value[1]

        resolve(items)
        rules = {key: self._rule(raw, f"{key} on {where}") for key, raw in out.items()}
        for key, value in stated.items():
            rules[key]["value"] = value
        return rules

    def _span(self, name: str, span: dict[str, Any]) -> dict[str, Any]:
        templates = _names(span)
        if not templates:
            self.open.append(f"the name of {name} spans is not read")
        entry = {"kind": span.get("kind"), "name_templates": templates, "brief": _line(span.get("brief")),
                 "attributes": self._rules(span.get("attributes", []), name)}
        if "MAY be set to `INTERNAL`" in str(span.get("note", "")):
            entry["same_process"] = True  # a model or a memory in the same process may be an internal span
        if "`invoke_{framework_entrypoint}`" in str(span.get("note", "")):
            self.entrypoints[str(span.get("kind"))] = name
        if self.no_usage & {*OPERATIONS.get(name, ())}:
            entry["no_usage"] = True
        return entry

    def _refinement(self, name: str, refinement: dict[str, Any], types: dict[str, dict[str, Any]]) -> dict[str, Any]:
        base = refinement.get("ref", "")
        items = refinement.get("attributes", [])
        stated = {item.get("ref") for item in items if "requirement_level" in item}
        rules = self._rules(items, name)
        entry: dict[str, Any] = {"span": base, "attributes": {
            key: rule for key, rule in rules.items() if key in stated or key not in types.get(base, {}).get("attributes", {})}}
        said = str(refinement.get("note", "")) + "".join(str(item.get("note", "")) for item in items if item.get("ref") == "gen_ai.provider.name")
        provider = re.search(r'MUST be set to `"?([^`"]+)"?`', said)
        if provider:
            entry["provider"] = provider[1]
        elif base.startswith("gen_ai.") and OPERATIONS.get(base) != TOOL:
            self.open.append(f"nothing says when {name} applies")
        if OPERATIONS.get(base) == TOOL:  # a tool that loads a skill or runs a command may carry more in its name
            given = refinement.get("name") or {}
            templates = given.get("templates") or re.findall(r"`([^`]*\{[^`]+)`", given.get("note", ""))
            if len(templates) > 1:
                entry["name_templates"] = templates
        return entry

    def _operations(self, types: dict[str, dict[str, Any]]) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
        known = self.attributes["gen_ai.operation.name"]["members"]
        operations: dict[str, dict[str, str]] = {name: {} for name in known}
        protocols: dict[str, dict[str, str]] = {}
        for name, span in types.items():
            if name in PROTOCOLS:
                protocols.setdefault(PROTOCOLS[name], {})[span["kind"]] = name
            elif name not in OPERATIONS:
                self.open.append(f"the type {name} is unknown, so nothing says which operations belong to it")
            for operation in OPERATIONS.get(name, ()):
                if operation in operations:
                    operations[operation][span["kind"]] = name
        self.open += [f"the operation {name} has no type of span" for name, kinds in operations.items() if not kinds]
        if self.entrypoints:
            operations["invoke_*"] = self.entrypoints
        return operations, protocols


def _source(ref: str) -> str:
    """The repository of a version."""
    release = re.fullmatch(r"v1\.(\d+)\.\d+", ref)
    return GENERAL if release and 28 <= int(release[1]) <= 41 else SOURCE


def fetch(ref: str, folder: Path) -> tuple[str, str]:
    """A checkout of the conventions at a tag, branch or commit, with its commit and date."""
    def git(*words: str) -> str:
        return subprocess.run(["git", "-C", str(folder), *words], check=True, capture_output=True, text=True).stdout.strip()

    folder.mkdir(parents=True, exist_ok=True)
    git("init", "--quiet")
    git("fetch", "--quiet", "--depth", "1", f"https://github.com/{_source(ref)}", ref)
    git("checkout", "--quiet", "FETCH_HEAD")
    commit, date = git("log", "-1", "--format=%H %cs").split()
    return commit, date


def earlier_names(folder: Path) -> list[str]:
    """The lists of outdated names, from the version of the general conventions that this one builds on."""
    manifest = folder / "model/manifest.yaml"
    if not manifest.exists():
        return [path.read_text(encoding="utf-8") for name in OUTDATED for path in (folder / "model" / name).glob("deprecated/registry-deprecated.yaml")]
    [tag] = re.findall(r"semantic-conventions\.git@(v[\d.]+)\[model\]", manifest.read_text(encoding="utf-8"))
    texts = []
    for name in OUTDATED:
        address = f"https://raw.githubusercontent.com/open-telemetry/semantic-conventions/{tag}/model/{name}/deprecated/registry-deprecated.yaml"
        with urllib.request.urlopen(address, timeout=60) as answer:
            texts.append(answer.read().decode("utf-8"))
    return texts


def build(folder: Path, commit: str, date: str, ref: str = "") -> tuple[dict[str, Any], list[str]]:
    """The data of the version in the folder, and its open points."""
    source = _source(ref)
    before = json.loads(PACKAGE.read_text(encoding="utf-8"))["attributes"] if source == SOURCE and ref not in BEFORE else {}
    made = Build(folder, ref, earlier_names(folder), before)
    return {"format": FORMAT, "source": source, "commit": commit, "date": date, **made.data}, sorted(set(made.open))


def changes(data: Any, other: Any) -> Any:
    """What makes the other data out of these, as a JSON Merge Patch (RFC 7396): null takes a part away."""
    if not isinstance(data, dict) or not isinstance(other, dict):
        return other
    return {**{key: None for key in data if key not in other},
            **{key: changes(data.get(key), value) for key, value in other.items() if key not in data or value != data[key]}}


def save(data: Any, target: Path) -> None:
    target.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def read(ref: str) -> tuple[dict[str, Any], int]:
    """The data of a version, and how many points of it are open."""
    with tempfile.TemporaryDirectory() as folder:
        data, unread = build(Path(folder), *fetch(ref, Path(folder)), ref)
    print(f"{data['version']} of {data['date']}: {len(data['attributes'])} attributes, {len(data['spans'])} types of spans, "
          f"{len(data['refinements'])} refinements", *(f"open: {point}" for point in unread), sep="\n")
    return data, len(unread)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ref", default=BUNDLED, help=f"tag, branch or commit of the conventions (default: {BUNDLED})")
    parser.add_argument("--to", type=Path, default=PACKAGE, help="where the data is written (default: the package)")
    parser.add_argument("--earlier", action="store_true", help="write the versions before the one that the package carries instead")
    args = parser.parse_args()
    if not args.earlier:
        data, unread = read(args.ref)
        save(data, args.to)
        return 1 if unread else 0
    versions = [read(ref) for ref in BEFORE]
    # Each version as what differs from the one after it. Most of the data is the same in all of them.
    save([changes(after, data) for after, data in zip([{}, *(data for data, _ in versions)], [data for data, _ in versions])], EARLIER)
    return 1 if any(unread for _, unread in versions) else 0


if __name__ == "__main__":
    sys.exit(main())
