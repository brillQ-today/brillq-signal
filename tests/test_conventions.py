"""Other versions of the conventions: read from a file, checked against, and built from their sources."""

import copy
import json
import runpy
from pathlib import Path

import pytest
from test_signal import GOOD_CHAT, save, span, trace

from brillq_signal import Conventions, conventions, lint, make_span, span_type
from brillq_signal.cli import main

ROOT = Path(__file__).resolve().parent.parent


def other_version():
    """A version made up from the one of the package, with the kinds of changes that the conventions go through."""
    data = copy.deepcopy(dict(conventions()))
    data["version"] = "v9.0.0"
    inference = data["spans"]["gen_ai.client.inference"]
    del inference["same_process"]
    data["attributes"]["gen_ai.usage.input_tokens"]["deprecated"] = {"replacement": "gen_ai.usage.read_tokens"}
    data["attributes"]["gen_ai.usage.read_tokens"] = {"type": "int", "brief": "", "stability": "development"}
    inference["attributes"]["gen_ai.usage.read_tokens"] = inference["attributes"].pop("gen_ai.usage.input_tokens")
    inference["attributes"]["gen_ai.request.service_tier"] = {
        "level": "conditionally_required", "condition": "If `openai.api.type` is set.", "when": {"set": "openai.api.type"}}
    inference["name_templates"] = ["{gen_ai.operation.name}: {gen_ai.request.model}", "{gen_ai.operation.name}"]
    data["operations"]["call_tool"] = {"internal": "gen_ai.tool.call"}
    data["spans"]["gen_ai.tool.call"] = {**data["spans"]["gen_ai.execute_tool"], "name_templates": ["{gen_ai.operation.name} {gen_ai.tool.name}"]}
    data["tools"] = ["gen_ai.tool.call"]
    data["attributes"]["gen_ai.operation.name"]["members"].append("call_tool")
    return Conventions(data)


def test_a_trace_is_checked_against_another_version():
    chat, tool = make_span("chat gpt-x", GOOD_CHAT), make_span("call_tool", {"gen_ai.operation.name": "call_tool"}, kind="internal")
    assert lint([chat]).findings == [] and span_type(tool) == "unknown"
    version = other_version()
    report = lint([chat, tool], version)
    assert report.version == "v9.0.0" and report.to_dict()["conventions"] == "v9.0.0" and "conventions v9.0.0" in report.to_markdown()
    assert report.by_type == {"gen_ai.client.inference": 1, "gen_ai.tool.call": 1} and span_type(tool, version) == "gen_ai.tool.call"
    assert {(f.code, f.attribute or f.message) for f in report.findings} == {
        ("deprecated-attribute", "gen_ai.usage.input_tokens"), ("missing-recommended", "gen_ai.usage.read_tokens"),
        ("missing-conditional", "gen_ai.request.service_tier"), ("span-name", "name"),
        ("missing-required", "gen_ai.tool.name"), ("tool-outside-agent", "parentSpanId")}
    assert "span name should be 'chat: gpt-x'" in {f.message for f in report.findings}
    assert lint([chat]).findings == [] and span_type(tool) == "unknown"  # the version of the package stays as it is


def test_suggested_names_come_from_the_version_that_is_checked_against():
    typed = make_span("chat gpt-x", {**GOOD_CHAT, "gen_ai.usage.read_token": 1})
    for version, hint in ((None, "my_app.usage.read_token"), (other_version(), "gen_ai.usage.read_tokens"), (None, "my_app.usage.read_token")):
        [finding] = [f for f in lint([typed], version).findings if f.code == "unknown-attribute"]
        assert finding.message == "gen_ai.usage.read_token is not in the conventions" and hint in finding.fix


def test_the_version_is_an_option_of_the_command(tmp_path, capsys):
    traces = save(tmp_path, json.dumps(trace([span("chat gpt-x", "1", None, 3, GOOD_CHAT)])))
    version = tmp_path / "next.json"
    version.write_text(json.dumps(other_version()), encoding="utf-8")
    assert main(["check", str(traces), "--strict"]) == 0 and "(conventions v0.1.0)" in capsys.readouterr().out
    assert main(["check", str(traces), "--strict", "--conventions", str(version), "--report", str(tmp_path / "r.html")]) == 1
    out = capsys.readouterr().out
    assert "(conventions v9.0.0)" in out and "record gen_ai.usage.read_tokens = 120 in its place" in out
    assert "OpenTelemetry GenAI conventions v9.0.0" in (tmp_path / "r.html").read_text(encoding="utf-8")
    assert main(["conventions", str(version)]) == 0 and "gen_ai.tool.call (internal)" in capsys.readouterr().out


@pytest.mark.parametrize(("content", "message"), [
    ("[]", "holds no conventions"), ('{"version": "v1"}', "holds no conventions"), ("{", "not valid JSON"),
    (None, "was made for another version of brillQ Signal (format 2, this one reads 1)")])
def test_a_file_that_holds_no_conventions_is_named(tmp_path, capsys, content, message):
    path = save(tmp_path, json.dumps({**conventions(), "format": 2}) if content is None else content)
    assert main(["conventions", str(path)]) == 2
    assert message in capsys.readouterr().err


def test_what_the_package_carries():
    """Everything that the rules look up in the data is there."""
    conv = conventions()
    known = {"set", "true", "failed", "methods", "operation", "more", "only"}
    for name, spec in conv["spans"].items():
        assert spec["kind"] in ("client", "server", "internal") and spec["name_templates"], name
    for group in (conv["spans"], conv["refinements"]):
        for spec in group.values():
            for key, rule in spec["attributes"].items():
                assert key in conv["attributes"] or key.startswith(("http.", "rpc.", "azure.", "process.", "url.", "network.", "client.", "user_agent.", "server.")), key
                assert rule.get("when", {}).keys() <= known and (rule["condition"] or "when" not in rule)
    types = {name for kinds in (conv["operations"] | conv["protocols"]).values() for name in kinds.values()}
    assert types == conv["spans"].keys() and set(conv["operations"]) == {*conv["attributes"]["gen_ai.operation.name"]["members"], "invoke_*"}
    assert set(conv["tools"]) | set(conv["callers"]) <= types and set(conv["private"]) <= conv["attributes"].keys()
    assert {spec.get("provider") for spec in conv["refinements"].values()} == {None, "openai", "anthropic", "aws.bedrock", "azure.ai.inference"}


# The tool that builds the data -------------------------------------------------------------------

MANIFEST = "schema_url: https://opentelemetry.io/schemas/semconv-genai-dev/0.3.0-dev\n"
REGISTRY = """
attributes:
  - key: gen_ai.operation.name
    type:
      members:
        - {id: chat, value: chat}
        - {id: execute_tool, value: execute_tool}
    brief: The operation.
  - {key: gen_ai.request.model, type: string, brief: The model.}
  - {key: gen_ai.provider.name, type: {members: [{id: openai, value: openai}]}, brief: The provider.}
  - {key: gen_ai.tool.name, type: string, brief: The tool.}
  - key: gen_ai.input.messages
    type: any
    brief: The messages.
    note: This attribute is likely to contain sensitive information.
    annotations: {type: {json_schema: model/gen-ai/messages.json}}
  - {key: gen_ai.usage.old_tokens, type: int, brief: Old., deprecated: {reason: renamed, renamed_to: gen_ai.usage.tokens}}
  - {key: gen_ai.usage.tokens, type: int, brief: Tokens.}
"""
SPANS = """
attribute_groups:
  - id: attributes.common
    attributes:
      - {ref: gen_ai.operation.name, requirement_level: required}
      - ref: server.port
        requirement_level: {conditionally_required: If `server.address` is set.}
spans:
  - type: gen_ai.client.inference
    kind: client
    brief: A call.
    note: "**Span kind** SHOULD be `CLIENT` and MAY be set to `INTERNAL` for a model in the same process."
    name: NAME
    attributes:
      - ref_group: attributes.common
      - {ref: gen_ai.request.model, requirement_level: {conditionally_required: If available.}}
      - {ref: gen_ai.usage.tokens, requirement_level: recommended}
      - {ref: error.type, requirement_level: {conditionally_required: If the operation ended in an error.}}
  - type: gen_ai.execute_tool
    kind: internal
    name: {templates: ["{gen_ai.operation.name} {gen_ai.tool.name}"]}
    attributes:
      - ref_group: attributes.common
      - {ref: gen_ai.tool.name, requirement_level: required}
span_refinements:
  - id: openai.gen_ai.client.inference
    ref: gen_ai.client.inference
    note: gen_ai.provider.name MUST be set to `"openai"`.
    attributes:
      - {ref: gen_ai.request.model, requirement_level: required}
"""
SCHEMA = {"$schema": "x", "title": "Messages", "type": "array", "items": {"$ref": "#/$defs/Message"},
          "$defs": {"Message": {"type": "object", "description": "One.", "properties": {"role": {"type": "string"}}, "required": ["role"]}}}
OUTDATED = """
groups:
  - attributes:
      - {id: gen_ai.system, type: string, brief: Deprecated., deprecated: {reason: uncategorized, note: "Replaced by `gen_ai.provider.name`."}}
      - {id: gen_ai.request.model, type: string, brief: Listed already., deprecated: {reason: uncategorized, note: Moved.}}
"""


def built(tmp_path, *changes, schema=SCHEMA, before=()):
    """The data of a small version of the conventions, and what the tool could not read in it."""
    pytest.importorskip("yaml")
    tool = runpy.run_path(str(ROOT / "tools" / "build_conventions.py"))
    registry, spans = REGISTRY, SPANS.replace("NAME", '{templates: ["{gen_ai.operation.name} {gen_ai.request.model}", "{gen_ai.operation.name}"]}')
    for old, new in changes:
        assert (registry + spans).count(old) == 1
        registry, spans = registry.replace(old, new), spans.replace(old, new)
    folder = tmp_path / "model" / "gen-ai"
    folder.mkdir(parents=True)
    for name, text in (("../manifest.yaml", MANIFEST), ("registry.yaml", registry), ("spans.yaml", spans), ("messages.json", json.dumps(schema))):
        (folder / name).write_text(text, encoding="utf-8")
    made = tool["Build"](tmp_path, "", [OUTDATED], {key: {} for key in before})
    return Conventions({"format": 1, "source": "made up", "commit": "", "date": "2027-01-01", **made.data}), sorted(made.open)


def test_a_version_is_built_and_checked_against(tmp_path):
    version, unread = built(tmp_path)
    assert unread == [] and version["version"] == "v0.3.0" and version.keys() == conventions().keys()
    calls = version["spans"]["gen_ai.client.inference"]
    assert calls["same_process"] and calls["attributes"]["server.port"] == {
        "level": "conditionally_required", "condition": "If `server.address` is set.", "when": {"set": "server.address"}}
    assert version["content"]["gen_ai.input.messages"]["$defs"]["Message"].keys() == {"type", "properties", "required"}
    assert version["private"] == ["gen_ai.input.messages"]
    good = {"gen_ai.operation.name": "chat", "gen_ai.provider.name": "openai", "gen_ai.request.model": "m", "gen_ai.usage.tokens": 3}
    assert [f for f in lint([make_span("chat m", good)], version).findings] == []
    bad = {**good, "gen_ai.system": "x", "gen_ai.usage.old_tokens": 3, "gen_ai.input.messages": [{}], "server.address": "a"}
    del bad["gen_ai.request.model"]
    assert {f.message for f in lint([make_span("x", bad)], version).findings if f.level != "info"} == {
        "gen_ai.system is deprecated", "gen_ai.usage.old_tokens is deprecated",
        "gen_ai.input.messages does not follow its JSON schema: [0].role is missing", "server.port is required when server.address is set",
        "gen_ai.request.model is required on gen_ai.client.inference spans", "span name should be 'chat'"}


@pytest.mark.parametrize(("sentence", "templates"), [
    ("**Span name** SHOULD be `{gen_ai.operation.name} {gen_ai.request.model}`.", ["{gen_ai.operation.name} {gen_ai.request.model}"]),
    ("**Span name** SHOULD be `{a} {b}` if `b`\n is available. Otherwise, it SHOULD be\n `{a}`.", ["{a} {b}", "{a}"]),
    ("**Span name** SHOULD follow the format `{a} {target}`\n where target SHOULD match `{gen_ai.tool.name}`. Otherwise it SHOULD be `{a}`.",
     ["{a} {gen_ai.tool.name}", "{a} {gen_ai.prompt.name}", "{a}"])])
def test_names_are_read_from_sentences(tmp_path, sentence, templates):
    version, unread = built(tmp_path, ('{templates: ["{gen_ai.operation.name} {gen_ai.request.model}", "{gen_ai.operation.name}"]}', json.dumps({"note": sentence})))
    assert unread == [] and version["spans"]["gen_ai.client.inference"]["name_templates"] == templates


@pytest.mark.parametrize(("change", "said"), [
    (("If available.", "If `gen_ai.tool.name` is long."), "the condition of gen_ai.request.model on gen_ai.client.inference is not read: If `gen_ai.tool.name` is long."),
    (("type: gen_ai.execute_tool", "type: gen_ai.run_tool"), "the type gen_ai.run_tool is unknown, so nothing says which operations belong to it"),
    (("{id: chat, value: chat}", "{id: chat, value: chat}\n        - {id: dream, value: dream}"), "the operation dream has no type of span"),
    (('MUST be set to `"openai"`', "is OpenAI"), "nothing says when openai.gen_ai.client.inference applies"),
    (('{templates: ["{gen_ai.operation.name} {gen_ai.tool.name}"]}', "{note: Anything.}"), "the name of gen_ai.execute_tool spans is not read"),
    (("type: string, brief: The tool.", "type: string, brief: The tool., note: This attribute may contain sensitive information."),
     "gen_ai.tool.name may hold sensitive information, and nothing says whether it records a conversation")])
def test_what_the_tool_does_not_know_is_an_open_point(tmp_path, change, said):
    assert said in built(tmp_path, change)[1]


def test_lost_attributes_and_unchecked_schemas_are_open_points(tmp_path):
    schema = {**SCHEMA, "maxItems": 5}
    assert built(tmp_path, schema=schema, before=["gen_ai.request.model", "gen_ai.lost"])[1] == [
        "gen_ai.lost is gone, and nothing says what replaces it",
        "the JSON schema of gen_ai.input.messages uses 'maxItems', which the library does not check"]


def test_only_a_version_after_the_one_in_the_package_can_lose_an_attribute(tmp_path, monkeypatch):
    """One before it, as --earlier reads them for the package, does not have what came later."""
    built(tmp_path)
    build = runpy.run_path(str(ROOT / "tools" / "build_conventions.py"))["build"]
    monkeypatch.setitem(build.__globals__, "earlier_names", lambda folder: [OUTDATED])
    monkeypatch.setitem(build.__globals__, "BEFORE", ("v0.0.9",))
    assert "mcp.method.name is gone, and nothing says what replaces it" in build(tmp_path, "", "", "v0.3.0")[1]
    assert build(tmp_path, "", "", "v0.0.9")[1] == []
