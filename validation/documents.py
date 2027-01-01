"""What the documents of the conventions say about a span, read from their tables and sentences.

The checker leaves some requirements out: conditions such as "If `server.address` is set", the pages of the single
providers, spans for MCP, and the JSON schemas of some attributes. A problem that only brillQ Signal reports is looked up
here. This code reads the documents and the schemas of one version of the conventions and shares nothing with the library.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

# The page for each operation. Operations and pages are being renamed, so the coming names are listed too.
MEMORY = ("search_memory", "create_memory", "update_memory", "upsert_memory", "delete_memory", "create_memory_store", "delete_memory_store")
PAGES: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("chat", "generate_content", "text_completion", "complete_text"), ("gen_ai.client.inference",)),
    **dict.fromkeys(("embeddings", "embed"), ("gen_ai.client.embeddings", "gen_ai.client.embedding")),
    **dict.fromkeys(("retrieval", "retrieve"), ("gen_ai.retrieval",)),
    **dict.fromkeys(MEMORY, ("gen_ai.memory.client", "gen_ai.client.memory")),
    **dict.fromkeys(("realtime_inference", "generate_realtime"), ("gen_ai.realtime_inference.client", "gen_ai.client.realtime_inference")),
    **dict.fromkeys(("user_speech", "capture_speech"), ("gen_ai.user_speech.internal", "gen_ai.user_speech")),
    **dict.fromkeys(("execute_tool", "call_tool"), ("gen_ai.execute_tool", "gen_ai.tool.call")),
    **dict.fromkeys(("invoke_agent", "invoke_workflow", "invoke_runner"), ("gen_ai.invoke_agent.internal", "gen_ai.agent.invocation")),
    "fetch_response": ("gen_ai.fetch_response.client", "gen_ai.client.fetch_response", "gen_ai.client.response.fetch"),
    "create_agent": ("gen_ai.create_agent.client", "gen_ai.client.agent.management"),
    "plan": ("gen_ai.plan.internal", "gen_ai.agent.planning"),
}
CLIENT_PAGES: dict[str, tuple[str, ...]] = {
    "invoke_agent": ("gen_ai.client.invoke_agent", "gen_ai.client.agent.invocation"),
    **dict.fromkeys(("retrieval", "retrieve"), ("gen_ai.retrieval.client", "gen_ai.client.retrieval")),
}
URI_REQUESTS = ("resources/read", "resources/subscribe", "resources/unsubscribe")
BLOCK = re.compile(r'<!-- weaver \.(?:registry|refinements)\.spans\[\] \| select\(\.(?:type|id) == "([^"]+)"\).*?-->(.*?)<!-- endweaver -->', re.S)
ROW = re.compile(r"^\| \[`([^`]+)`\]\([^)]*\) \| [^|]* \| ((?:[^|\\]|\\\|)*) \| [^|]* \| ((?:[^|\\]|\\\|)*) \|", re.M)
# Words in the description of an attribute that stands only on some spans, although its level names no condition.
AT_WILL = ("if specified", "was asked to return")


@dataclass(frozen=True)
class Page:
    text: str
    rows: dict[str, str]  # attribute: requirement level and condition, as they are written
    at_will: set[str]  # attributes for what a request may leave out


def _page(text: str) -> Page:
    rows, at_will = {}, set()
    for attribute, level, description in ROW.findall(text):
        if any(words in description for words in AT_WILL):
            at_will.add(attribute)
        note = re.search(r"\[(\d+)\]$", level.strip())
        if note:  # the condition stands below the table
            [condition] = re.findall(rf"^\*\*\[{note[1]}\] `{re.escape(attribute)}`:\*\* (.*)", text, re.M)
            level = level.strip().removesuffix(f"[{note[1]}]") + condition
        rows[attribute] = level.strip()
    return Page(text, rows, at_will)


class Documents:
    def __init__(self, folder: Path) -> None:
        """``folder`` is docs/ of the conventions. Either every span has a page of its own there, or the documents about
        GenAI hold a marked block for each."""
        self.schemas = {file.stem: Draft202012Validator(json.loads(file.read_text(encoding="utf-8")))
                        for file in (folder.parent / "model/gen-ai").glob("*.json")}
        files = sorted(folder.glob("*/registry/spans/*.md"))
        self.pages = {file.stem.removeprefix("refinement."): _page(file.read_text(encoding="utf-8")) for file in files}
        attributes = folder / "gen-ai/registry/README.md"
        if not files:
            attributes = folder / "registry/attributes/gen-ai.md"
            for file in sorted((folder / "gen-ai").glob("*.md")):
                for name, text in BLOCK.findall(file.read_text(encoding="utf-8")):
                    self.pages.setdefault(name, _page(text))
        words = attributes.read_text(encoding="utf-8")
        listed = words.split("`gen_ai.provider.name` has the following list of well-known values")[1]
        self.providers = set(re.findall(r"^\| `([^`]+)`", listed.split("\n---\n")[0].split("\n**[")[0], re.M))
        self.no_usage = {operation for operation, note in re.findall(r"^\| `(\w+)` \| [^|]* \[(\d+)\] \|", words, re.M)
                         if f"**[{note}]:** Instrumentations SHOULD NOT report token usage" in words}

    def of(self, span: dict[str, Any]) -> list[Page]:
        """The pages that describe the span, the one of its provider first."""
        attributes = span["attributes"]
        for protocol in ("mcp", "a2a"):
            if f"{protocol}.method.name" in attributes:
                return [self.pages[f"{protocol}.{'server' if span['kind'] == 'server' else 'client'}"]]
        operation = str(attributes.get("gen_ai.operation.name", "")).lower()
        names = (*(CLIENT_PAGES.get(operation, ()) if span["kind"] == "client" else ()), *PAGES.get(operation, ()))
        name = next((each for each in names if each in self.pages), "")
        provider = str(attributes.get("gen_ai.provider.name", "")).lower().replace("azure.ai.inference", "azure.ai")
        return [self.pages[each] for each in (f"{provider}.{name}", f"{provider}.{name.removeprefix('gen_ai.')}", name) if each in self.pages]

    def verdict(self, span: dict[str, Any], kind: str, attribute: str) -> str:
        """Whether the documents bear the problem out: "yes", "no", or "open" when the span does not tell."""
        if kind == "missing attribute":
            return self._missing(span, attribute)
        if kind == "name of the span":
            return self._name(span)
        if kind == "kind of the span":
            return self._kind(span)
        if kind == "content":
            return self._content(span["attributes"][attribute], self.schemas.get(re.sub(r"[._]", "-", attribute)))
        if kind == "meaning":
            return self._meaning(span, attribute)
        return "open"

    def _content(self, value: Any, schema: Draft202012Validator | None) -> str:
        if schema is None:
            return "open"
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except ValueError:
                return "yes"  # a structured value may be recorded as text, and then the text is JSON
        return "no" if schema.is_valid(value) else "yes"

    def _missing(self, span: dict[str, Any], attribute: str) -> str:
        attributes = span["attributes"]
        if attributes.get(attribute) not in (None, "", []):
            return "no"
        pages = self.of(span)
        if not pages and attribute == "gen_ai.operation.name":
            # Without an operation any table for GenAI may be the right one, and all of them ask for the operation.
            tables = [page for name, page in self.pages.items() if "a2a." not in name and "mcp." not in name and attribute in page.rows]
            return "yes" if tables and all(page.rows[attribute] == "`Required`" for page in tables) else "open"
        level = next((page.rows[attribute] for page in pages if attribute in page.rows), "")
        if not level:
            return "no"
        if level in ("`Required`", "`Recommended`"):
            return "open" if attribute in pages[0].at_will else "yes"
        method = attributes.get("mcp.method.name")
        conditions = {
            "If `server.address` is set": bool(attributes.get("server.address")),
            "When `server.address` is set": bool(attributes.get("server.address")),
            "When `client.address` is set": bool(attributes.get("client.address")),
            "When `gen_ai.operation.name` is `invoke_agent`": attributes.get("gen_ai.operation.name") == "invoke_agent",
            "If the request was a streaming request": attributes.get("gen_ai.request.stream") is True,
            "If and only if the request is streaming. If unset, the request is assumed to be non-streaming": "gen_ai.response.time_to_first_chunk" in attributes,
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

    def _meaning(self, span: dict[str, Any], attribute: str) -> str:
        """By the notes below the tables. The limits of a number, such as 1 for top-p, are in none of the documents."""
        attributes, pages = span["attributes"], self.of(span)
        parts = re.findall(rf"^\*\*\[\d+\] `([^`]+)`:\*\* The value SHOULD be included in .*`{re.escape(attribute)}`", pages[0].text if pages else "", re.M)
        unwanted = attribute.startswith("gen_ai.usage.") and attributes.get("gen_ai.operation.name") in self.no_usage
        return "yes" if unwanted or any(attributes.get(part, 0) > attributes[attribute] for part in parts) else "open"

    def _name(self, span: dict[str, Any]) -> str:
        pages = self.of(span)
        text = pages[-1].text.partition("**Span name")[2].partition("**Span kind")[0] if pages else ""
        templates = re.findall(r"^\d+\. `([^`]+)`$", text, re.M) or re.findall(r"SHOULD (?:be|follow the format) `([^`]+)`", text)[:1]
        if not templates:
            return "open"
        spelled = [template.replace("{target}", target) for template in templates
                   for target in (("{gen_ai.tool.name}", "{gen_ai.prompt.name}") if "{target}" in template else ("",))]
        for template in [*spelled, templates[0].split(" ")[0]]:  # without the other values the operation stands alone
            words = [str(span["attributes"].get(word[1:-1]) or "") if word.startswith("{") else word for word in template.split(" ")]
            if all(words):
                break
        if span["name"] == " ".join(words):
            return "no"
        return "open" if len(words) == 1 and span["name"].startswith(f"{words[0]} ") else "yes"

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
