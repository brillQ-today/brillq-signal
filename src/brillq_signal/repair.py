"""How to put a finding right, in one sentence: what to write instead, or where a missing value usually comes from.

A value is repeated only when it is a number, true or false, or a word that the conventions list. So no sentence tells
what somebody said to a model. Following a sentence does not lead to another finding about the same attribute.
"""

from __future__ import annotations

import json
from typing import Any

from .otlp import double, whole
from .rules import Conventions, conventions, types_of
from .spans import Span, blank

# Where the value of an attribute comes from when one records it by hand. The words of the conventions do for the others.
SOURCES = {
    "gen_ai.operation.name": 'what the span does: "chat" for a call of a model, "execute_tool" for a tool, "invoke_agent" for an agent',
    "gen_ai.provider.name": 'the provider that the request goes to, such as "openai", "anthropic" or "aws.bedrock"',
    "gen_ai.system": 'the provider that the request goes to, such as "openai", "anthropic" or "aws.bedrock"',
    "gen_ai.request.model": "the name of the model in the request",
    "gen_ai.request.stream": "true, because the response came in chunks",
    "gen_ai.response.model": "the name of the model in the response",
    "gen_ai.response.id": "the id of the response",
    "gen_ai.response.status": 'the status in the response, such as "completed"',
    "gen_ai.response.finish_reasons": 'the reasons in the response as a list with one for each choice, such as ["stop"]',
    "gen_ai.response.time_to_first_chunk": "the seconds from the start of the request to the first chunk",
    "gen_ai.usage.input_tokens": "all input tokens that the response counts, including those from a cache",
    "gen_ai.usage.output_tokens": "all output tokens that the response counts, including those for reasoning",
    "gen_ai.embeddings.dimension.count": "the length of the vectors in the response",
    "gen_ai.tool.name": "the name under which the model calls the tool",
    "gen_ai.prompt.name": "the name of the prompt, which is params.name of the request",
    "mcp.method.name": 'the method of the message, such as "tools/call"',
    "mcp.protocol.version": 'the version of the protocol that client and server agreed on, such as "2025-06-18"',
    "mcp.resource.uri": "the address of the resource, which is params.uri of the request",
    "network.transport": '"pipe" for stdio, or "tcp" or "quic" for HTTP',
    "a2a.method.name": 'the method of the request, such as "SendMessage"',
    "a2a.protocol.version": 'the version of the protocol that the request names, such as "1.0"',
    "openai.api.type": '"chat_completions" or "responses", depending on the address that was called',
    "server.address": 'the host that the request goes to, such as "api.openai.com"',
    "server.port": "the port that the request goes to, such as 443",
    "client.port": "the port that the request came from",
    "error.type": 'the class of the exception or the code of the error, such as "TimeoutError" or "429", and "_OTHER" when nobody knows',
}
CONTENT = {
    "gen_ai.input.messages": '[{"role": "user", "parts": [{"type": "text", "content": "..."}]}]',
    "gen_ai.output.messages": '[{"role": "assistant", "parts": [{"type": "text", "content": "..."}], "finish_reason": "stop"}]',
    "gen_ai.system_instructions": '[{"type": "text", "content": "..."}]',
    "gen_ai.tool.definitions": '[{"type": "function", "name": "...", "parameters": {"type": "object"}}]',
    "gen_ai.retrieval.documents": '[{"id": "...", "score": 0.9}]',
    "gen_ai.memory.records": '[{"id": "...", "content": "..."}]',
    "gen_ai.tool.call.result": '{"value": "..."}',
}
# For each type how a sentence calls it, and an example where the conventions give none.
TYPES: dict[str, tuple[str, Any]] = {"int": ("whole number", 1), "double": ("number", 0.5), "boolean": ("boolean", True),
                                     "string": ("text", "..."), "string[]": ("list of texts", ["..."])}
MESSAGES = {"prompt": "gen_ai.input.messages", "completion": "gen_ai.output.messages"}


def _otlp(kind: str, value: Any) -> str:
    """How OTLP JSON writes a value of this type."""
    if kind == "string[]":
        return '"arrayValue": {"values": [' + ", ".join("{" + _otlp("string", item) + "}" for item in value) + "]}"
    name = {"int": "intValue", "double": "doubleValue", "boolean": "boolValue"}.get(kind, "stringValue")
    return f'"{name}": {json.dumps(str(value) if kind == "int" else value, ensure_ascii=False)}'


def _meant(kind: str, raw: Any) -> Any:
    """What a value says that was recorded in another type, when it is a number, or true or false. None for the rest."""
    if kind == "boolean":
        return {"true": True, "false": False}.get(str(raw).lower()) if isinstance(raw, (bool, str)) else None
    return whole(raw) if kind == "int" else double(raw) if kind == "double" else None


def typed(key: str, raw: Any, conv: Conventions) -> str:
    """For a value of the wrong type: the type that it needs."""
    meta = conv["attributes"][key]
    kind = "string" if meta["type"] == "enum" else meta["type"]
    if kind not in TYPES:
        return f"record it as {kind}"
    word, example = TYPES[kind]
    meant = _meant(kind, raw)
    if meant is not None:
        return f"record the {word} {json.dumps(meant)}, in OTLP JSON {_otlp(kind, meant)}"
    known = meta.get("example") or (meta.get("members") or ["https://..." if meta.get("uri") else example])[0]
    return f"record a {word}, in OTLP JSON like {_otlp(kind, known)}"


def renamed(old: str, key: str, span: Span, conv: Conventions) -> str:
    """For a name that the conventions do not know, or not any more: the name that takes its place, with the value in
    the form that it has there."""
    value, meta = span.attributes[old], conv["attributes"][key]
    if not blank(span.attributes.get(key)):
        return f"leave it out, {key} is there"
    if "members" in meta and isinstance(value, str):
        word = meta.get("earlier", {}).get(value.lower(), value.lower())
        meant = word if word in meta["members"] else None
    else:
        meant = _meant(meta["type"], value)
    if meant is not None:
        return f"record {key} = {json.dumps(meant)} in its place"
    wanted = types_of(meta["type"])
    return f"give it the name {key}" + (f", and {typed(key, value, conv)}" if wanted and span.types.get(old) not in {None, *wanted} else "")


def outdated(key: str, span: Span, conv: Conventions) -> str:
    """For an attribute that the conventions have given up."""
    replacement = conv["attributes"].get(key, {}).get("deprecated", {}).get("replacement")
    if replacement:
        return renamed(key, replacement, span, conv)
    messages = MESSAGES.get(key.split(".")[1], "")
    if messages in conv["attributes"]:
        return f"record the messages in {messages} as {CONTENT[messages]}, or leave them out"
    return "leave it out" + (f", because {conv['version']} records messages as events" if messages else "")  # up to v1.36.0


def source(key: str, conv: Conventions) -> str:
    """Where the value of an attribute comes from."""
    if key in SOURCES:
        return f"record {SOURCES[key]}"
    meta = conv["attributes"].get(key, {})
    brief = str(meta.get("brief", "")).rstrip(".")
    words = brief[:1].lower() + brief[1:] if brief.startswith(("The ", "A ", "An ")) else f"what the conventions describe as {brief!r}" if brief else "it"
    return f"record {words}" + (f", such as {json.dumps(meta['example'], ensure_ascii=False)}" if "example" in meta else "")


def came_later(key: str, conv: Conventions) -> bool:
    """Whether the latest release has an attribute that this earlier version does not have."""
    latest = conventions()
    return conv["date"] < latest["date"] and key not in conv["attributes"] and "deprecated" not in latest["attributes"].get(key, {"deprecated": {}})


def name_the_version() -> str:
    """For a span that follows a later version than the one that it names."""
    return f'name the version that the span follows, in OTLP JSON "schemaUrl": "{conventions()["schema_url"]}"'


def stand_in(key: str, span: Span, conv: Conventions) -> str | None:
    """The attribute that holds the value of a missing one, under an outdated or a misspelt name."""
    if blank(span.attributes.get(key)):
        for other, value in span.attributes.items():
            meta = conv["attributes"].get(other)
            if not blank(value) and key == (meta.get("deprecated", {}).get("replacement") if meta else conv.intended(other)):
                return other
    return None


def absent(key: str, rule: dict[str, Any], span: Span, conv: Conventions) -> str:
    """For an attribute that is missing: another one of the span that holds its value, or where it comes from."""
    other = stand_in(key, span, conv)
    if other:
        return f"{other} holds it: {renamed(other, key, span, conv)}"
    later = str(conventions()["attributes"].get(key, {}).get("deprecated", {}).get("replacement"))
    if not blank(span.attributes.get(later)) and came_later(later, conv):
        return f"{later} holds it, and {conv['version']} does not have that one: {name_the_version()}"
    return f'record "{rule["value"]}"' if "value" in rule else source(key, conv)


def one_of(members: list[str]) -> str:
    """The words that the conventions list for an attribute."""
    return ", ".join(f'"{member}"' for member in members)
