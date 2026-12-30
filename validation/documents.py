"""What the documents of the conventions say about a span, read from their tables and sentences.

The checker leaves some requirements out: conditions such as "If `server.address` is set", the pages of the single
providers, and spans for MCP. A problem that only brillQ Signal reports is looked up here. This code reads the documents
in docs/gen-ai of the pinned release and shares nothing with the library.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

INFERENCE = ("chat", "generate_content", "text_completion")
MEMORY = ("search_memory", "create_memory", "update_memory", "upsert_memory", "delete_memory", "create_memory_store", "delete_memory_store")
TYPES = {**dict.fromkeys(INFERENCE, "gen_ai.client.inference"), **dict.fromkeys(MEMORY, "gen_ai.memory.client"),
         "embeddings": "gen_ai.client.embeddings", "fetch_response": "gen_ai.fetch_response.client", "create_agent": "gen_ai.create_agent.client",
         "execute_tool": "gen_ai.execute_tool", "plan": "gen_ai.plan.internal", "retrieval": "gen_ai.retrieval",
         "realtime_inference": "gen_ai.realtime_inference.client", "user_speech": "gen_ai.user_speech.internal",
         "invoke_workflow": "gen_ai.invoke_agent.internal", "invoke_runner": "gen_ai.invoke_agent.internal"}
PAGES = {("openai", "gen_ai.client.inference"): "openai.gen_ai.client.inference",
         ("openai", "gen_ai.fetch_response.client"): "openai.fetch_response.client",
         ("anthropic", "gen_ai.client.inference"): "anthropic.gen_ai.client.inference",
         ("aws.bedrock", "gen_ai.client.inference"): "aws.bedrock.gen_ai.client.inference",
         ("azure.ai.inference", "gen_ai.client.inference"): "azure.ai.gen_ai.client.inference"}
URI_REQUESTS = ("resources/read", "resources/subscribe", "resources/unsubscribe")
BLOCK = re.compile(r'<!-- weaver \.(?:registry|refinements)\.spans\[\] \| select\(\.(?:type|id) == "([^"]+)"\).*?-->(.*?)<!-- endweaver -->', re.S)
ROW = re.compile(r"^\| \[`([^`]+)`\]\([^)]*\) \| [^|]* \| ((?:[^|\\]|\\\|)*) \|", re.M)


@dataclass(frozen=True)
class Page:
    file: str
    text: str
    rows: dict[str, str]  # attribute: requirement level and condition, as they are written


class Documents:
    def __init__(self, folder: Path) -> None:
        self.pages: dict[str, Page] = {}
        for file in sorted(folder.glob("*.md")):
            for name, text in BLOCK.findall(file.read_text(encoding="utf-8")):
                rows = {}
                for attribute, level in ROW.findall(text):
                    note = re.search(r"\[(\d+)\]$", level.strip())
                    if note:  # the condition stands below the table
                        [condition] = re.findall(rf"^\*\*\[{note[1]}\] `{re.escape(attribute)}`:\*\* (.*)", text, re.M)
                        level = level.strip().removesuffix(f"[{note[1]}]") + condition
                    rows[attribute] = level.strip()
                self.pages.setdefault(name, Page(file.name, text, rows))
        registry = (folder.parent / "registry/attributes/gen-ai.md").read_text(encoding="utf-8")
        listed = registry.split("`gen_ai.provider.name` has the following list of well-known values")[1].split("\n---\n")[0].split("\n**[")[0]
        self.providers = set(re.findall(r"^\| `([^`]+)`", listed, re.M))

    def of(self, span: dict[str, Any]) -> list[Page]:
        """The pages that describe the span, the one of its provider first."""
        attributes = span["attributes"]
        for protocol in ("mcp", "a2a"):
            if f"{protocol}.method.name" in attributes:
                return [self.pages[f"{protocol}.{'server' if span['kind'] == 'server' else 'client'}"]]
        operation = str(attributes.get("gen_ai.operation.name", "")).lower()
        name = TYPES.get(operation, "")
        if operation == "invoke_agent":
            name = "gen_ai.client.invoke_agent" if span["kind"] == "client" else "gen_ai.invoke_agent.internal"
        page = PAGES.get((str(attributes.get("gen_ai.provider.name", "")).lower(), name), "")
        return [self.pages[each] for each in (page, name) if each in self.pages]

    def verdict(self, span: dict[str, Any], kind: str, attribute: str) -> str:
        """Whether the documents bear the problem out: "yes", "no", or "open" when the span does not tell."""
        if kind == "missing attribute":
            return self._missing(span, attribute)
        if kind == "name of the span":
            return self._name(span)
        if kind == "kind of the span":
            return self._kind(span)
        return "open"

    def _missing(self, span: dict[str, Any], attribute: str) -> str:
        attributes = span["attributes"]
        if attributes.get(attribute) not in (None, "", []):
            return "no"
        pages = self.of(span)
        if not pages and attribute == "gen_ai.operation.name":
            # Without an operation any table for GenAI may be the right one, and all of them ask for the operation.
            tables = [page for name, page in self.pages.items() if not name.startswith(("mcp.", "a2a."))]
            return "yes" if all(page.rows[attribute] == "`Required`" for page in tables) else "open"
        level = next((page.rows[attribute] for page in pages if attribute in page.rows), "")
        if not level:
            return "no"
        if level in ("`Required`", "`Recommended`"):
            return "yes"
        method = attributes.get("mcp.method.name")
        conditions = {
            "If `server.address` is set": bool(attributes.get("server.address")),
            "When `server.address` is set": bool(attributes.get("server.address")),
            "When `client.address` is set": bool(attributes.get("client.address")),
            "When `gen_ai.operation.name` is `invoke_agent`": attributes.get("gen_ai.operation.name") == "invoke_agent",
            "If the request was a streaming request": attributes.get("gen_ai.request.stream") is True,
            "When operation is related to a specific tool": method == "tools/call",
            "SHOULD be set to `execute_tool` when the operation describes a tool call": method == "tools/call",
            "When operation is related to a specific prompt": method == "prompts/get",
            "When the client executes a request type that includes a resource URI parameter": method in URI_REQUESTS,
        }
        words = level.split("` ", 1)[1]
        for condition, holds in conditions.items():
            # "When `gen_ai.operation.name` is `invoke_agent`, if applicable" asks for something more.
            if words.removesuffix(".") == condition or words.startswith(f"{condition} and SHOULD NOT be set otherwise"):
                return "yes" if holds else "no"
        return "open"

    def _name(self, span: dict[str, Any]) -> str:
        attributes, pages = span["attributes"], self.of(span)
        sentence = re.search(r"\*\*Span name\*\* SHOULD (?:be|follow the format) `([^`]+)`", pages[-1].text) if pages else None
        if sentence is None:
            return "open"
        operation, _, subject = sentence[1].partition(" ")
        first = str(attributes.get(operation[1:-1], "")) if operation.startswith("{") else operation
        names = ("gen_ai.tool.name", "gen_ai.prompt.name") if subject == "{target}" else (subject[1:-1],)
        second = next((str(attributes[name]) for name in names if attributes.get(name) not in (None, "")), "")
        if span["name"] == f"{first} {second}".strip():
            return "no"
        return "open" if not second and span["name"].startswith(f"{first} ") else "yes"

    def _kind(self, span: dict[str, Any]) -> str:
        pages = self.of(span)
        sentence = re.search(r"\*\*Span kind\*\* SHOULD be `(\w+)`(.*?)\n\n", pages[0].text, re.S) if pages else None
        if sentence is None:
            return "open"
        if span["kind"] == sentence[1].lower():
            return "no"
        if span["kind"] == "internal" and "MAY be set to `INTERNAL`" in sentence[2]:
            # Only for a model in the same process. The providers that the conventions list run in another one.
            return "yes" if str(span["attributes"].get("gen_ai.provider.name", "")).lower() in self.providers else "open"
        return "yes"
