"""Build the data of brillQ Signal from a version of the OpenTelemetry GenAI semantic conventions.

Usage (development only, needs PyYAML and git):

    python tools/build_conventions.py                               # the release that the package carries
    python tools/build_conventions.py --ref main --to next.json     # any other tag, branch or commit

The output lists every attribute (type, stability, enum members, deprecation and replacement), every span type (kind,
name templates, and the requirement level of each attribute after resolving attribute groups), the span type of every
operation, and the JSON schemas of the attributes that hold messages, tools and documents.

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
PACKAGE = Path(__file__).resolve().parent.parent / "src" / "brillq_signal" / "conventions.json"
OUTDATED = ("gen-ai", "openai", "mcp")  # folders of the general conventions that list names of earlier versions

CORE = {
    "server.address": {"type": "string", "brief": "Server domain name, IP address or Unix domain socket name."},
    "server.port": {"type": "int", "brief": "Server port number."},
    "error.type": {"type": "string", "brief": "Describes a class of error the operation ended with."},
    "network.transport": {"type": "string", "brief": "Transport protocol."},
    "network.protocol.name": {"type": "string", "brief": "Application layer protocol."},
    "network.protocol.version": {"type": "string", "brief": "Version of the protocol."},
    "url.full": {"type": "string", "brief": "Absolute URL."},
    "rpc.response.status_code": {"type": "string", "brief": "Status code of the RPC."},
    "jsonrpc.request.id": {"type": "string", "brief": "JSON-RPC request id."},
    "jsonrpc.protocol.version": {"type": "string", "brief": "JSON-RPC protocol version."},
    "client.address": {"type": "string", "brief": "Client address."},
    "client.port": {"type": "int", "brief": "Client port."},
}

# Attributes that the conventions carry on under another name, while the list of outdated names only says that they
# were moved.
MOVED = {"gen_ai.usage.cache_creation.input_tokens": "gen_ai.usage.cache_write.input_tokens",
         "openai.request.service_tier": "gen_ai.request.service_tier",
         "openai.response.service_tier": "gen_ai.response.service_tier"}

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
    "gen_ai.client.inference": MODEL,
    "gen_ai.realtime_inference.client": REALTIME, "gen_ai.client.realtime_inference": REALTIME,
    "gen_ai.user_speech.internal": SPEECH, "gen_ai.user_speech": SPEECH,
    "gen_ai.client.embeddings": EMBEDDINGS, "gen_ai.client.embedding": EMBEDDINGS,
    "gen_ai.retrieval.client": RETRIEVAL, "gen_ai.client.retrieval": RETRIEVAL, "gen_ai.retrieval": RETRIEVAL,
    "gen_ai.fetch_response.client": ("fetch_response",), "gen_ai.client.fetch_response": ("fetch_response",),
    "gen_ai.client.response.fetch": ("fetch_response",),
    "gen_ai.memory.client": MEMORY, "gen_ai.client.memory": MEMORY,
    "gen_ai.create_agent.client": ("create_agent",), "gen_ai.client.agent.management": ("create_agent",),
    "gen_ai.client.invoke_agent": ("invoke_agent",), "gen_ai.client.agent.invocation": ("invoke_agent",),
    "gen_ai.invoke_agent.internal": AGENT, "gen_ai.agent.invocation": AGENT,
    "gen_ai.plan.internal": ("plan",), "gen_ai.agent.planning": ("plan",),
    "gen_ai.execute_tool": TOOL, "gen_ai.tool.call": TOOL,
}
PROTOCOLS = {f"{protocol}.{side}{more}": f"{protocol}.method.name"
             for protocol in ("mcp", "a2a") for side in ("client", "server") for more in ("", ".operation")}

# Conditions of a requirement that a span answers, and what the library looks at.
URI_REQUESTS = ["resources/read", "resources/subscribe", "resources/unsubscribe"]
CONDITIONS: tuple[tuple[str, dict[str, Any]], ...] = (
    (r"(?:if|when) `(?P<set>[a-z0-9_.]+)` is set", {}),
    (r"when `gen_ai\.operation\.name` is `(?P<operation>\w+)`", {}),
    (r"when `gen_ai\.operation\.name` is `(?P<operation>\w+)`, .+", {"more": True}),
    (r"if the request was a streaming request", {"true": "gen_ai.request.stream"}),
    (r"if (?:and only if )?the operation (?:fails|ended in an error)", {"failed": True}),
    (r"if the tool call failed or its result object indicates an error", {"failed": True}),
    (r"when operation is related to a specific tool", {"methods": ["tools/call"]}),
    (r"should be set to `execute_tool` when the operation describes a tool call and should not be set otherwise", {"methods": ["tools/call"]}),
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

WORDS = {"$schema", "title", "description", "default", "examples", "deprecated", "format"}  # they do not decide anything
CHECKED = {"type", "$ref", "anyOf", "properties", "required", "additionalProperties", "const", "enum", "items", "$defs", "not"}


def _without_words(schema: Any, names: bool = False) -> Any:
    """The schema without the parts that are only read by people. Below "properties" and "$defs" the keys are names."""
    if isinstance(schema, list):
        return [_without_words(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {key: _without_words(value, key in ("properties", "$defs")) for key, value in schema.items()
            if names or key not in WORDS}


def _keywords(schema: Any, names: bool = False) -> set[str]:
    if isinstance(schema, list):
        return set().union(*map(_keywords, schema))
    if not isinstance(schema, dict):
        return set()
    return set().union(() if names else schema, *(_keywords(value, key in ("properties", "$defs")) for key, value in schema.items()))


def _type(raw: Any) -> tuple[str, list[str] | None]:
    if isinstance(raw, dict) and "members" in raw:
        return "enum", [str(m.get("value")) for m in raw["members"]]
    return str(raw), None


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


class Build:
    """One version of the conventions as data, and the points that the tables of this file do not cover."""

    def __init__(self, folder: Path, outdated: list[str], before: dict[str, Any]) -> None:
        """``folder`` is a checkout of the conventions, ``outdated`` the texts of the lists of earlier names, and
        ``before`` the attributes that the package carries."""
        self.open: list[str] = []
        self.attributes: dict[str, dict[str, Any]] = {}
        self.content: dict[str, Any] = {}
        groups: dict[str, list[Any]] = {}
        spans: dict[str, dict[str, Any]] = {}
        refinements: dict[str, dict[str, Any]] = {}
        manifest = yaml.safe_load((folder / "model/manifest.yaml").read_text(encoding="utf-8"))
        for path in sorted((folder / "model").glob("*/*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            for attribute in data.get("attributes") or []:
                self._attribute(folder, attribute)
            groups |= {group["id"]: group.get("attributes", []) for group in data.get("attribute_groups") or []}
            spans |= {span["type"]: span for span in data.get("spans") or []}
            refinements |= {refinement["id"]: refinement for refinement in data.get("span_refinements") or []}
        for text in outdated:
            self._earlier_names(yaml.safe_load(text))
        for key, value in CORE.items():
            self.attributes.setdefault(key, {**value, "stability": "stable"})
        self.open += [f"{key} is gone, and nothing says what replaces it" for key in before.keys() - self.attributes.keys()]
        self.groups = groups
        types = {name: self._span(name, span) for name, span in spans.items()}
        operations, protocols = self._operations(types)
        version = re.search(r"/(\d+\.\d+\.\d+)(-unreleased)?[^/]*$", manifest["schema_url"])
        if version is None:
            self.open.append(f"the address of the schema names no version: {manifest['schema_url']}")
        self.data = {
            "version": f"v{version[1]}{version[2] or ''}" if version else "unknown",
            "attributes": dict(sorted(self.attributes.items())),
            "operations": operations,
            "protocols": protocols,
            # Spans of tools, and the spans that one expects somewhere above them.
            "tools": sorted({name for name in types if OPERATIONS.get(name) == TOOL}),
            "callers": sorted({name for name in types if OPERATIONS.get(name) in (MODEL, AGENT, ("invoke_agent",))}),
            "spans": types,
            "refinements": {name: self._refinement(name, refinement, types) for name, refinement in refinements.items()},
            "content": self.content,
            "private": sorted(PRIVATE & self.attributes.keys()),
        }

    def _attribute(self, folder: Path, attribute: dict[str, Any]) -> None:
        key = attribute["key"]
        kind, members = _type(attribute.get("type"))
        entry: dict[str, Any] = {"type": kind, "brief": " ".join(str(attribute.get("brief", "")).split()),
                                 "stability": attribute.get("stability", "development")}
        if members:
            entry["members"] = members
        if attribute.get("deprecated"):
            entry["deprecated"] = {"replacement": _replacement(attribute["deprecated"], r"`([a-z0-9_.]+)`")}
        self.attributes[key] = entry
        if WARNING.search(str(attribute.get("note", ""))) and key not in PRIVATE | WRITTEN_BEFOREHAND:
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
                brief = " ".join(str(attribute.get("brief", "")).split())
                replacement = _replacement(attribute.get("deprecated", {}), r"(?:Replaced by|use|Use) `([a-z0-9_.]+)`", brief)
                self.attributes[key] = {"type": _type(attribute.get("type"))[0], "brief": brief, "stability": "deprecated",
                                        "deprecated": {"replacement": replacement or MOVED.get(key)}}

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
                return rule
        if level in ("recommended", "conditionally_required") and re.search(r"`|error|fail", words) and words not in NOT_ANSWERED:
            self.open.append(f"the condition of {where} is not read: {rule['condition']}")
        return rule

    def _rules(self, items: list[Any], where: str) -> dict[str, dict[str, Any]]:
        """The attributes of a span with their requirement level, groups resolved. A later entry replaces an earlier one."""
        out: dict[str, dict[str, Any]] = {}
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

        resolve(items)
        return {key: self._rule(raw, f"{key} on {where}") for key, raw in out.items()}

    def _span(self, name: str, span: dict[str, Any]) -> dict[str, Any]:
        templates = _names(span)
        if not templates:
            self.open.append(f"the name of {name} spans is not read")
        entry = {"kind": span.get("kind"), "name_templates": templates, "brief": " ".join(str(span.get("brief", "")).split()),
                 "attributes": self._rules(span.get("attributes", []), name)}
        if "MAY be set to `INTERNAL`" in str(span.get("note", "")):
            entry["same_process"] = True  # a model or a memory in the same process may be an internal span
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
        return operations, protocols


def fetch(ref: str, folder: Path) -> tuple[str, str]:
    """A checkout of the conventions at a tag, branch or commit, with its commit and date."""
    def git(*words: str) -> str:
        return subprocess.run(["git", "-C", str(folder), *words], check=True, capture_output=True, text=True).stdout.strip()

    folder.mkdir(parents=True, exist_ok=True)
    git("init", "--quiet")
    git("fetch", "--quiet", "--depth", "1", f"https://github.com/{SOURCE}", ref)
    git("checkout", "--quiet", "FETCH_HEAD")
    commit, date = git("log", "-1", "--format=%H %cs").split()
    return commit, date


def earlier_names(folder: Path) -> list[str]:
    """The lists of outdated names, from the version of the general conventions that this one builds on."""
    manifest = (folder / "model/manifest.yaml").read_text(encoding="utf-8")
    [tag] = re.findall(r"semantic-conventions\.git@(v[\d.]+)\[model\]", manifest)
    texts = []
    for name in OUTDATED:
        address = f"https://raw.githubusercontent.com/open-telemetry/semantic-conventions/{tag}/model/{name}/deprecated/registry-deprecated.yaml"
        with urllib.request.urlopen(address, timeout=60) as answer:
            texts.append(answer.read().decode("utf-8"))
    return texts


def build(folder: Path, commit: str, date: str) -> tuple[dict[str, Any], list[str]]:
    """The data of the version in the folder, and its open points."""
    made = Build(folder, earlier_names(folder), json.loads(PACKAGE.read_text(encoding="utf-8"))["attributes"])
    return {"format": FORMAT, "source": SOURCE, "commit": commit, "date": date, **made.data}, sorted(set(made.open))


def save(data: dict[str, Any], target: Path) -> None:
    target.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--ref", default=BUNDLED, help=f"tag, branch or commit of the conventions (default: {BUNDLED})")
    parser.add_argument("--to", type=Path, default=PACKAGE, help="where the data is written (default: the package)")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        data, unread = build(Path(folder), *fetch(args.ref, Path(folder)))
    save(data, args.to)
    print(f"{data['version']} of {data['date']}: {len(data['attributes'])} attributes, {len(data['spans'])} types of spans, "
          f"{len(data['refinements'])} refinements -> {args.to}")
    for point in unread:
        print(f"open: {point}")
    return 1 if unread else 0


if __name__ == "__main__":
    sys.exit(main())
