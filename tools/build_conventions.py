"""Build src/brillq_signal/conventions.json from the OpenTelemetry GenAI semantic conventions.

Usage (development only, needs PyYAML):

    git clone --branch v0.1.0 https://github.com/open-telemetry/semantic-conventions-genai
    git clone https://github.com/open-telemetry/semantic-conventions
    python tools/build_conventions.py semantic-conventions-genai/model \
        semantic-conventions/model/gen-ai/deprecated/registry-deprecated.yaml

The output lists every attribute (type, stability, enum members, deprecation
and replacement), every span type (kind, span name template, and the
requirement level of each attribute after resolving attribute groups), and the
JSON schemas of the attributes that hold messages, tools and documents.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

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


# Attributes that the GenAI repository carries under another name, with the same description,
# while the old registry only says that they were moved.
MOVED = {"gen_ai.usage.cache_creation.input_tokens": "gen_ai.usage.cache_write.input_tokens"}


# Attributes with a JSON schema that says how the value is built. The other schemas only ask for an object.
CONTENT = ("gen_ai.input.messages", "gen_ai.output.messages", "gen_ai.system_instructions", "gen_ai.tool.definitions",
           "gen_ai.retrieval.documents", "gen_ai.memory.records")
WORDS = {"$schema", "title", "description", "default", "examples", "deprecated", "format"}  # they do not decide anything


def _without_words(schema, names: bool = False):
    """The schema without the parts that are only read by people. Below "properties" and "$defs" the keys are names."""
    if isinstance(schema, list):
        return [_without_words(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    return {key: _without_words(value, key in ("properties", "$defs")) for key, value in schema.items()
            if names or key not in WORDS}


def _type(raw) -> tuple[str, list[str] | None]:
    if isinstance(raw, dict) and "members" in raw:
        return "enum", [str(m.get("value")) for m in raw["members"]]
    return str(raw), None


def _level(raw) -> tuple[str, str]:
    if raw is None:
        return "recommended", ""
    if isinstance(raw, str):
        return raw, ""
    key = next(iter(raw))
    return key, str(raw[key]).strip()


def _replacement(deprecated, pattern: str, brief: str = "") -> str | None:
    """The attribute to use instead: the renamed_to field, or a name in the text."""
    if isinstance(deprecated, dict) and deprecated.get("renamed_to"):
        return str(deprecated["renamed_to"])
    match = re.search(pattern, json.dumps(deprecated) + " " + brief)
    return match.group(1) if match else None


def main(model_dir: str, deprecated_file: str | None = None) -> int:
    root = Path(model_dir)
    attributes: dict[str, dict] = {}
    groups: dict[str, list] = {}
    spans: dict[str, dict] = {}
    refinements: dict[str, dict] = {}
    content: dict[str, dict] = {}
    manifest = yaml.safe_load((root / "manifest.yaml").read_text(encoding="utf-8"))
    for path in sorted(root.glob("*/*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        for attr in data.get("attributes", []) or []:
            kind, members = _type(attr.get("type"))
            entry = {"type": kind, "brief": " ".join(str(attr.get("brief", "")).split()),
                     "stability": attr.get("stability", "development")}
            if members:
                entry["members"] = members
            if attr.get("deprecated"):
                entry["deprecated"] = {"replacement": _replacement(attr["deprecated"], r"`([a-z0-9_.]+)`")}
            attributes[attr["key"]] = entry
            if attr["key"] in CONTENT:
                schema = root.parent / attr["annotations"]["type"]["json_schema"]
                content[attr["key"]] = _without_words(json.loads(schema.read_text(encoding="utf-8")))
        for group in data.get("attribute_groups", []) or []:
            groups[group["id"]] = group.get("attributes", [])
        for span in data.get("spans", []) or []:
            spans[span["type"]] = span
        for refinement in data.get("span_refinements", []) or []:
            refinements[refinement["id"]] = refinement
    if deprecated_file:
        old = yaml.safe_load(Path(deprecated_file).read_text(encoding="utf-8"))
        for group in old.get("groups", []):
            for attr in group.get("attributes", []) or []:
                if "id" not in attr or attr["id"] in attributes:
                    continue
                replacement = _replacement(attr.get("deprecated", {}), r"(?:Replaced by|use|Use) `([a-z0-9_.]+)`",
                                           str(attr.get("brief", "")))
                replacement = replacement or MOVED.get(attr["id"])
                kind, members = _type(attr.get("type"))
                attributes[attr["id"]] = {"type": kind, "brief": " ".join(str(attr.get("brief", "")).split()),
                                          "stability": "deprecated",
                                          "deprecated": {"replacement": replacement}}
    for key, value in CORE.items():
        attributes.setdefault(key, {**value, "stability": "stable"})

    def resolve(items: list, out: dict[str, dict], seen: set[str]) -> None:
        for item in items:
            if "ref_group" in item:
                name = item["ref_group"]
                if name not in seen:
                    seen.add(name)
                    resolve(groups.get(name, []), out, seen)
                continue
            key = item.get("ref") or item.get("key")
            if not key:
                continue
            level, condition = _level(item.get("requirement_level"))
            previous = out.get(key)
            if previous is None or "requirement_level" in item:
                out[key] = {"level": level, "condition": condition}

    span_out = {}
    for name, span in spans.items():
        resolved: dict[str, dict] = {}
        resolve(span.get("attributes", []), resolved, set())
        note = (span.get("name") or {}).get("note", "")
        templates = re.findall(r"SHOULD (?:be|follow the format) `([^`]+)`", note)
        span_out[name] = {"kind": span.get("kind"), "name_templates": templates,
                          "brief": " ".join(str(span.get("brief", "")).split()), "attributes": resolved}
    refinement_out = {}
    for name, ref in refinements.items():
        resolved = {}
        resolve(ref.get("attributes", []), resolved, set())
        base = span_out.get(ref.get("ref"), {}).get("attributes", {})
        explicit = {item.get("ref") for item in ref.get("attributes", []) if "requirement_level" in item}
        kept = {key: rule for key, rule in resolved.items() if key in explicit or key not in base}
        note = (ref.get("name") or {}).get("note", "")
        refinement_out[name] = {"span": ref.get("ref"), "attributes": kept}
        # Tools that load skills or run commands may carry more in their name.
        templates = [t for t in re.findall(r"`([^`]*\{[^`]+)`", note) if ref.get("ref") == "gen_ai.execute_tool"]
        if len(templates) > 1:
            refinement_out[name]["name_templates"] = templates
    out = {
        "source": "open-telemetry/semantic-conventions-genai",
        "schema_url": manifest.get("schema_url"),
        "version": "v0.1.0",
        "attributes": dict(sorted(attributes.items())),
        "spans": span_out,
        "refinements": refinement_out,
        "content": {key: content[key] for key in CONTENT},
    }
    target = Path(__file__).resolve().parent.parent / "src" / "brillq_signal" / "conventions.json"
    target.write_text(json.dumps(out, indent=1, sort_keys=False) + "\n", encoding="utf-8")
    print(f"{len(attributes)} attributes, {len(span_out)} span types, {len(refinement_out)} refinements -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(*sys.argv[1:]))
