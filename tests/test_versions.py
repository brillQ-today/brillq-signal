"""The versions in the package: each of them holds what the rules look up, right spans stay without a finding, a span is
checked by the version that its instrumentation names, and the command compares several versions."""

import json
import re
import runpy
from pathlib import Path

import pytest
from test_signal import GOOD_CHAT, save

from brillq_signal import conventions, lint, lint_span, make_span, spans_from_otlp
from brillq_signal.cli import main
from brillq_signal.rules import _changed, versions

ROOT = Path(__file__).resolve().parent.parent
HELD = ["v0.1.0", "v1.41.1", "v1.41.0", "v1.40.0", "v1.39.0", "v1.38.0", "v1.37.0", "v1.36.0", "v1.35.0", "v1.34.0", "v1.33.0",
        "v1.32.0", "v1.31.0", "v1.30.0", "v1.29.0", "v1.28.0"]
CHAT = {"gen_ai.operation.name": "chat", "gen_ai.request.model": "gpt-4", "gen_ai.response.model": "gpt-4-0613", "gen_ai.response.id": "chatcmpl-1",
        "gen_ai.response.finish_reasons": ["stop"], "gen_ai.usage.input_tokens": 100, "gen_ai.usage.output_tokens": 180,
        "server.address": "api.example.com", "server.port": 443}
URL = "https://opentelemetry.io/schemas/"


def told(name, attributes, version, **more):
    """The errors and warnings about one span, by attribute."""
    return {finding.attribute: finding for finding in lint_span(make_span(name, attributes, **more), conventions(version))[0] if finding.level != "info"}


def test_which_versions_the_package_has():
    assert [one["version"] for one in versions()] == HELD and conventions() is versions()[0]
    assert [conventions(asked)["version"] for asked in ("0.1", "1.38", "v1.38.0", "1.41", "1.41.0")] == ["v0.1.0", "v1.38.0", "v1.38.0", "v1.41.1", "v1.41.0"]
    assert [one["date"] for one in versions()] == sorted((one["date"] for one in versions()), reverse=True)
    for asked in ("1.27", "1.4", "2", "v9.9.9"):
        with pytest.raises(ValueError, match=f"no conventions {asked.removeprefix('v')} in the package; it has v0.1.0, v1.41.1, "):
            conventions(asked)


def test_every_file_of_data_is_part_of_the_package():
    """An installation from PyPI holds only what pyproject.toml names."""
    package = ROOT / "src" / "brillq_signal"
    listed = re.search(r"^brillq_signal = (\[.+\])$", (ROOT / "pyproject.toml").read_text(encoding="utf-8"), re.M)
    held = {file for pattern in json.loads(listed[1]) for file in package.glob(pattern)}
    assert {"conventions.json", "earlier.json"} <= {file.name for file in held}
    assert [file for file in package.rglob("*") if file.is_file() and file.suffix not in (".py", ".pyc") and file not in held] == []


def value_of(key, rule, conv):
    """What a right span records for an attribute."""
    meta = conv["attributes"].get(key, {"type": "string"})
    return rule.get("value") or meta.get("example") or {"int": 7, "double": 0.5, "boolean": True, "string[]": ["a"]}.get(
        meta["type"], meta.get("members", ["https://example.com/a"])[0])


@pytest.mark.parametrize("version", HELD)
def test_a_span_that_has_what_its_version_asks_for_is_right(version):
    conv = conventions(version)
    for operation, kinds in conv["operations"].items():
        for kind, name in kinds.items():
            refinements = [(one["provider"], one["attributes"]) for one in conv["refinements"].values() if one["span"] == name and "provider" in one]
            for provider, more in [("acme", {}), *refinements]:
                rules = {**conv["spans"][name]["attributes"], **more}
                attrs = {key: value_of(key, rule, conv) for key, rule in rules.items()
                         if rule["level"] != "opt_in" and key != "error.type" and not key.startswith(("gen_ai.usage.", "gen_ai.prompt."))}
                attrs |= {key: 7 for key in rules if key in ("gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens") and not conv["spans"][name].get("no_usage")}
                attrs |= {"gen_ai.operation.name": operation.replace("*", "flow")} | ({conv.provider: provider} if conv.provider in rules or more else {})
                attrs |= {"gen_ai.response.time_to_first_chunk": 0.1, "gen_ai.request.stream": True} if "gen_ai.request.stream" in rules else {}
                template = conv["spans"][name]["name_templates"][0]
                right_name = re.sub(r"\{(.+?)\}", lambda place, attrs=attrs: str(attrs[place[1]]), template)
                found, tally = lint_span(make_span(right_name, attrs, kind=kind), conv)
                assert [str(finding) for finding in found if finding.level != "info"] == [], (version, name, operation, provider)
                assert tally.type == name and all({**tally.required, **tally.recommended, **tally.values}.values())


def test_what_the_versions_say_differently():
    for version in HELD[-9:]:  # up to v1.36.0 the provider had another name, and messages were events
        assert told("chat gpt-4", {**CHAT, "gen_ai.system": "openai"}, version) == {}, version
        assert told("chat gpt-4", CHAT, version).keys() == {"gen_ai.system"}
        found = told("chat gpt-4", {**CHAT, "gen_ai.system": "openai", "gen_ai.prompt": "Hi"}, version)
        assert found["gen_ai.prompt"].fix == f"leave it out, because {version} records messages as events"
        assert told("chat gpt-4", {**CHAT, "gen_ai.provider.name": "openai"}, version)["gen_ai.system"].fix == (
            f'gen_ai.provider.name holds it, and {version} does not have that one: name the version that the span follows, in OTLP JSON "schemaUrl": "{conventions()["schema_url"]}"')
    for version in HELD[:-9]:
        assert told("chat gpt-4", {**CHAT, "gen_ai.system": "openai"}, version)["gen_ai.system"].code == "deprecated-attribute"
    later = [finding for finding in lint_span(make_span("chat gpt-4", {**CHAT, "gen_ai.system": "openai", "gen_ai.input.messages": "[]"}), conventions("1.36"))[0]
             if finding.code == "unknown-attribute"]
    assert [(finding.level, finding.message) for finding in later] == [("info", "gen_ai.input.messages is not in v1.36.0 of the conventions, and v0.1.0 has it")]
    assert f'"schemaUrl": "{conventions()["schema_url"]}"' in later[0].fix


@pytest.mark.parametrize("value", ["text", 5, -1, 0.5, True, ["a"], [1], {"a": 1}, [{"role": "user"}]])
def test_a_version_does_not_judge_an_attribute_that_it_does_not_have(value):
    """Nothing in it says what the value has to be. One span has the attributes of all versions, most of them with a wrong value."""
    everything = {key: value for version in versions() for key in version["attributes"]} | {"gen_ai.operation.name": "chat"}
    for version in versions():
        about = {finding.attribute: finding.level for finding in lint_span(make_span("chat", everything), version)[0]}
        assert {key for key in everything.keys() - version["attributes"].keys() if about.get(key) == "error"} == set()


def test_values_that_a_version_has_replaced():
    spans = {"1.28": ("vertex_ai", None), "1.32": ("vertex_ai", None), "1.33": ("vertex_ai", "gcp.vertex_ai"), "1.36": ("gemini", "gcp.gemini")}
    for version, (recorded, instead) in spans.items():
        found = told("chat gpt-4", {**CHAT, "gen_ai.system": recorded}, version)
        assert found.keys() == ({"gen_ai.system"} if instead else set()), version
        assert not instead or (found["gen_ai.system"].code, found["gen_ai.system"].fix) == ("outdated-value", f'record "{instead}"')
    azure = {**CHAT, "gen_ai.system": "az.ai.inference", "azure.resource_provider.namespace": "Microsoft.CognitiveServices", "az.namespace": "Microsoft.CognitiveServices"}
    for version in HELD[-8:]:  # v1.35.0 and v1.36.0 call this value outdated in one place and demand it in another
        assert told("chat gpt-4", azure, version) == {}, version
    renamed = told("chat gpt-4", {**CHAT, "gen_ai.system": "mistral_ai"}, "1.38")["gen_ai.system"]
    assert renamed.fix == 'record gen_ai.provider.name = "mistral_ai" in its place'  # the name that v0.1.0 has for it came later


def test_embeddings_give_no_text():
    """Up to v1.32.0 they shared their type of span with texts: "GenAI embeddings requests don't use output tokens"."""
    vectors = {"gen_ai.operation.name": "embeddings", "gen_ai.system": "openai", "gen_ai.request.model": "e-3", "gen_ai.response.model": "e-3",
               "gen_ai.usage.input_tokens": 9, "server.address": "api.example.com", "server.port": 443}
    for version in ("1.29", "1.30", "1.31", "1.32"):
        assert told("embeddings e-3", vectors, version) == {}
        assert {"gen_ai.response.id", "gen_ai.usage.output_tokens"} <= told("chat e-3", {**vectors, "gen_ai.operation.name": "chat"}, version).keys()


def test_agents_in_the_same_process():
    """One type of span stood for all agents up to v1.40.0. Since v1.38.0 it says that those in the same process are internal."""
    agent = {"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": "a", "gen_ai.request.model": "m", "gen_ai.response.model": "m", "gen_ai.response.id": "1",
             "gen_ai.response.finish_reasons": ["stop"], "gen_ai.usage.input_tokens": 1, "gen_ai.usage.output_tokens": 1}
    for version in HELD[3:11]:
        named = {**agent, conventions(version).provider: "openai"}
        assert told("invoke_agent a", named, version, kind="internal") == {}, version
        assert told("invoke_agent a", named, version).keys() == {"server.address"}, version
    assert told("chat m", {**CHAT, "gen_ai.request.model": "m", "gen_ai.provider.name": "openai"}, "1.38", kind="internal").keys() == {"kind"}


def test_mcp_since_v1_39_0():
    call = {"mcp.method.name": "tools/call", "gen_ai.tool.name": "look_up", "gen_ai.operation.name": "execute_tool", "mcp.protocol.version": "2025-06-18",
            "network.transport": "tcp"}
    for version in HELD[1:5]:
        assert told("tools/call look_up", {**call, "error.type": "-32602", "rpc.response.status_code": "-32602"}, version, error=True) == {}, version
        assert told("tools/call look_up", {**call, "network.transport": "stdio"}, version)["network.transport"].fix == 'record "pipe"'
    assert told("tools/call look_up", {**call, "error.type": "-32602", "rpc.response.status_code": "-32602"}, "0.1", error=True).keys() == {"rpc.response.status_code"}


def export(*scopes):
    """One span in each scope, with what the scope names as its version."""
    return {"resourceSpans": [{"resource": {"attributes": [{"key": "service.name", "value": {"stringValue": "s"}}]}, "schemaUrl": URL + "1.28.0", "scopeSpans": [
        {"scope": {"name": "x"}, "schemaUrl": url, "spans": [{
            "traceId": "0af7651916cd43dd8448eb211c80319c", "spanId": f"b7ad6b716920333{number}", "name": "chat gpt-4", "kind": 3,
            "startTimeUnixNano": "1767225600000000000", "endTimeUnixNano": "1767225601000000000",
            "attributes": [{"key": key, "value": {"stringValue": value} if isinstance(value, str) else {"intValue": str(value)} if isinstance(value, int) else
                            {"arrayValue": {"values": [{"stringValue": item} for item in value]}}} for key, value in attrs.items()]}]}
        for number, (url, attrs) in enumerate(scopes)]}]}


def test_a_span_is_checked_by_the_version_that_it_names(tmp_path, capsys):
    before, after = {**CHAT, "gen_ai.system": "openai"}, {**CHAT, "gen_ai.provider.name": "acme"}
    spans = spans_from_otlp(export((URL + "1.36.0", before), ("", after), (URL + "1.45.0", after), (URL + "semconv-genai-dev/0.1.0-dev", after)))
    report = lint(spans)
    assert report.errors == report.warnings == [] and report.version == "v0.1.0 and v1.36.0" and report.completeness == report.correctness == 100
    assert lint(spans[:1]).version == "v1.36.0" and lint(spans[1:]).version == "v0.1.0" and lint([]).version == "v0.1.0"
    by_hand = lint(spans, conventions())  # a version that one names oneself counts for all
    assert by_hand.version == "v0.1.0" and {finding.code for finding in [*by_hand.errors, *by_hand.warnings]} == {"deprecated-attribute", "missing-required", "missing-recommended"}
    assert lint_span(spans[0])[0] == [] and lint_span(spans[0], conventions())[0]
    path = save(tmp_path, json.dumps(export((URL + "1.36.0", before))))
    assert main(["check", str(path), "--strict"]) == 0 and "(conventions v1.36.0)" in capsys.readouterr().out
    assert main(["check", str(path), "--strict", "--conventions", "0.1"]) == 1 and "(conventions v0.1.0)" in capsys.readouterr().out


def test_tools_under_an_agent_of_another_version():
    agent, tool = (make_span(name, {"gen_ai.operation.name": name}, kind="internal") for name in ("invoke_agent", "execute_tool"))
    agent.span_id, tool.parent_id, agent.schema_url, tool.schema_url = "1", "1", URL + "1.36.0", ""
    assert "tool-outside-agent" not in {finding.code for finding in lint([agent, tool]).findings}
    agent.schema_url, tool.schema_url = tool.schema_url, agent.schema_url
    assert "tool-outside-agent" not in {finding.code for finding in lint([agent, tool]).findings}


def test_what_has_to_change_for_another_version():
    spans = [make_span("chat gpt-4", {**CHAT, "gen_ai.system": "anthropic"}), make_span("chat", {**CHAT, "gen_ai.system": "acme", "gen_ai.request.model": 1})]
    old, latest = lint(spans, conventions("1.36")), lint(spans, conventions())
    assert {finding.attribute for finding in [*old.errors, *old.warnings]} == {"gen_ai.request.model", "name"}
    assert [(finding.code, finding.attribute, finding.span) for finding in latest.beyond(old)] == [
        (code, attribute, name) for name in ("chat gpt-4", "chat") for code, attribute in (("deprecated-attribute", "gen_ai.system"), ("missing-required", "gen_ai.provider.name"))]
    assert old.beyond(old) == [] and latest.beyond(latest) == []


def test_the_command_compares_versions(tmp_path, capsys):
    path = save(tmp_path, json.dumps(export(*[("", {**CHAT, "gen_ai.system": "anthropic"})] * 2)))
    command = ["check", str(path), "--strict", "--conventions", "1.36", "--conventions", "1.28", "--conventions", "0.1"]
    assert main(command) == 0  # the first one decides
    out = capsys.readouterr().out
    assert "0 errors, 0 warnings (conventions v1.36.0)." in out
    assert "\n\nBy v1.28.0: completeness 100/100, correctness 100/100, nothing else to change.\n" in out
    assert out.endswith("\n\nBy v0.1.0: completeness 86.6/100, correctness 92.3/100, 1 thing to change:\n"  # the outdated name and the missing one
                        '- gen_ai.system is deprecated (2 spans): record gen_ai.provider.name = "anthropic" in its place\n')
    assert main([*command, "--markdown"]) == 0 and capsys.readouterr().out.endswith(out[out.index("\n\nBy v1.28.0"):])
    assert main([*command, "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["conventions"] == "v1.36.0" and [(one["conventions"], len(one["findings"]), one["correctness"]) for one in data["further"]] == [("v1.28.0", 0, 100), ("v0.1.0", 4, 92.3)]
    assert data["further"][1]["findings"][0]["fix"] == 'record gen_ai.provider.name = "anthropic" in its place'
    assert main(["check", str(path), "--json"]) == 1 and "further" not in json.loads(capsys.readouterr().out)
    assert main([*command, "--conventions", "1.99"]) == 2 and "no conventions 1.99 in the package" in capsys.readouterr().err
    assert main(["conventions"]) == 0 and f"In the package: {', '.join(HELD)}" in capsys.readouterr().out
    assert main(["conventions", "1.29"]) == 0 and "semantic-conventions v1.29.0: 39 attributes\n  gen_ai.client (client): {gen_ai.operation.name}" in capsys.readouterr().out


# The tool that builds them ----------------------------------------------------------------------

REGISTRY = """
groups:
  - id: registry.gen_ai
    type: attribute_group
    attributes:
      - id: gen_ai.system
        type: {members: [{id: a, value: openai}, {id: b, value: gemini, deprecated: "Use 'gcp.gemini' instead."}, {id: c, value: gcp.gemini}]}
        brief: The provider.
      - {id: gen_ai.operation.name, type: {members: [{id: chat, value: chat}, {id: e, value: embeddings}, {id: i, value: invoke_agent}]}, brief: The operation.}
      - {id: gen_ai.request.model, type: string, brief: The model., examples: [gpt-4]}
      - {id: gen_ai.agent.name, type: string, brief: The agent.}
      - {id: gen_ai.usage.output_tokens, type: int, brief: The number of tokens.}
      - {id: gen_ai.input.messages, type: any, brief: The messages., note: "MUST follow [Input messages JSON schema](/docs/gen-ai/in.json)."}
"""
SPANS = """
groups:
  - id: attributes.common
    type: attribute_group
    attributes:
      - {ref: gen_ai.operation.name, requirement_level: required}
      - {ref: server.address, requirement_level: recommended}
      - {ref: gen_ai.request.model, requirement_level: {conditionally_required: If available.}}
  - id: span.gen_ai.inference.client
    type: span
    span_kind: client
    extends: attributes.common
    note: "**Span name** SHOULD be `{gen_ai.operation.name} {gen_ai.request.model}`. **Span kind** MAY be set to `INTERNAL`"
    attributes: [{ref: gen_ai.system, requirement_level: required}, {ref: gen_ai.usage.output_tokens, requirement_level: recommended}]
  - {id: span.gen_ai.embeddings.client, type: span, span_kind: client, extends: attributes.common,
     brief: "**Span name** SHOULD be `{gen_ai.operation.name} {gen_ai.request.model}`."}
  - id: span.gen_ai.invoke_agent.client
    type: span
    span_kind: client
    extends: attributes.common
    note: |
      `gen_ai.operation.name` SHOULD be `invoke_agent`.
      The **span name** SHOULD be `invoke_agent {gen_ai.agent.name}`.
      When `gen_ai.agent.name` is not available, it SHOULD be `invoke_agent`.
  - {id: span.aws.bedrock.client, type: span, extends: span.gen_ai.inference.client, attributes: [{ref: aws.bedrock.guardrail.id, requirement_level: required}]}
"""
AWS = "groups: [{id: registry.aws, attributes: [{id: aws.bedrock.guardrail.id, type: string, brief: A.}, {id: aws.s3.key, type: string, brief: B.}]}]"
OUTDATED = "groups: [{id: old, attributes: [{id: gen_ai.prompt, type: string, brief: Gone., deprecated: {reason: obsoleted}}]}]"


def test_a_version_in_the_older_layout_is_built(tmp_path):
    pytest.importorskip("yaml")
    tool = runpy.run_path(str(ROOT / "tools" / "build_conventions.py"))
    for name, text in (("model/gen-ai/registry.yaml", REGISTRY), ("model/gen-ai/spans.yaml", SPANS), ("model/aws/registry.yaml", AWS),
                       ("model/gen-ai/deprecated/registry-deprecated.yaml", OUTDATED), ("docs/gen-ai/in.json", '{"type": "array", "items": {"oneOf": [{"type": "object"}]}}')):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    data, unread = tool["build"](tmp_path, "c0ffee", "2025-07-05", "v1.36.0")
    assert unread == [] and data.keys() == conventions().keys() and data["source"] == "open-telemetry/semantic-conventions"
    assert data["version"] == "v1.36.0" and data["schema_url"] == URL + "1.36.0"
    assert data["attributes"]["gen_ai.system"]["members"] == ["openai", "gcp.gemini"] and data["attributes"]["gen_ai.system"]["earlier"] == {"gemini": "gcp.gemini"}
    assert data["attributes"]["gen_ai.prompt"]["deprecated"] == {} and "aws.s3.key" not in data["attributes"]
    assert data["content"] == {"gen_ai.input.messages": {"type": "array", "items": {"type": "object"}}}
    assert data["refinements"]["aws.bedrock.client"] == {"span": "gen_ai.inference.client", "provider": "aws.bedrock", "attributes": {"aws.bedrock.guardrail.id": {"level": "required", "condition": ""}}}
    agent = data["spans"]["gen_ai.invoke_agent.client"]
    assert agent["name_templates"] == ["invoke_agent {gen_ai.agent.name}", "invoke_agent"] and agent["same_process"]
    assert agent["attributes"]["server.address"] == {"level": "recommended", "condition": "", "when": {"kind": "client"}}
    assert data["operations"] == {"chat": {"client": "gen_ai.inference.client"}, "embeddings": {"client": "gen_ai.embeddings.client"}, "invoke_agent": {"client": "gen_ai.invoke_agent.client"}}


def test_each_version_is_stored_as_what_differs_from_the_next_one():
    tool = runpy.run_path(str(ROOT / "tools" / "build_conventions.py")) if pytest.importorskip("yaml") else {}
    stored = json.loads((ROOT / "src" / "brillq_signal" / "earlier.json").read_text(encoding="utf-8"))
    assert [*tool["BEFORE"]] == HELD[1:] and len(stored) == len(HELD) - 1
    earlier = [{}, *(dict(one) for one in versions()[1:])]
    for after, data, changes in zip(earlier, earlier[1:], stored, strict=False):
        assert tool["changes"](after, data) == changes and _changed(after, changes) == data
    assert tool["changes"]({"a": 1, "b": {"c": 1, "d": [1]}}, {"b": {"d": [2]}, "e": {}}) == {"a": None, "b": {"c": None, "d": [2]}, "e": {}}


def test_the_repository_of_a_version():
    source = runpy.run_path(str(ROOT / "tools" / "build_conventions.py"))["_source"] if pytest.importorskip("yaml") else None
    assert [source(ref).rpartition("-")[2] == "genai" for ref in ("v0.1.0", "main", "v1.27.0", "v1.28.0", "v1.41.1", "v1.42.0", "c0ffee")] == [True, True, True, False, False, True, True]


def test_a_right_span_of_today_needs_few_changes_for_the_version_before():
    """The newest general version and the first release of the GenAI conventions ask for the same things of a chat."""
    assert lint([make_span("chat gpt-x", GOOD_CHAT)], conventions("1.41")).errors == []
