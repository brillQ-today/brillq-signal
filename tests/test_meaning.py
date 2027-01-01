"""Values of the right type that cannot be true, that exclude one another, or that the conventions do not want. Next to
each mistake stands what is right and looks like it. The sentences that the rules follow stand in meaning.py."""

import math
import re

import pytest
from test_signal import GOOD_CHAT, ident, span, trace

from brillq_signal import Span, conventions, lint, lint_span, make_span, spans_from_otlp

IN, OUT = "gen_ai.usage.input_tokens", "gen_ai.usage.output_tokens"
FIRST, STREAM = "gen_ai.response.time_to_first_chunk", "gen_ai.request.stream"
REASONS, CHOICES, CONVERSATION = "gen_ai.response.finish_reasons", "gen_ai.request.choice.count", "gen_ai.conversation.id"
TRACE = "0af7651916cd43dd8448eb211c80319c"
TOOL = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "search", "gen_ai.tool.type": "function"}


def found(changes, error=False, base=GOOD_CHAT, name="chat gpt-x", kind="client"):
    """(level, code, attribute) of everything that is said about a good span with these changes."""
    attributes = {**base, **changes}
    return {(f.level, f.code, f.attribute) for f in lint_span(make_span(name, {k: v for k, v in attributes.items() if v is not None}, kind=kind, error=error))[0]}


@pytest.mark.parametrize(("key", "wrong", "right", "level"), [
    (IN, [-1], [0, 1, 2**40], "error"),  # "The number of tokens used in the GenAI input (prompt)."
    (OUT, [-5], [0], "error"),
    ("gen_ai.usage.reasoning.output_tokens", [-1], [0, 30], "error"),
    ("server.port", [0, -1, 65536], [1, 443, 65535], "error"),
    ("http.response.status_code", [0, 20, 1000], [100, 200, 503, 999], "error"),
    ("gen_ai.request.temperature", [-0.1, math.nan, math.inf], [0, 0.0, 1, 2.0], "warning"),
    ("gen_ai.request.top_p", [-0.1, 1.01, 2], [0, 0.0, 1, 1.0], "warning"),
    (CHOICES, [0, -1], [1, 8], "warning"),
    ("gen_ai.request.max_tokens", [], [0, -1], "warning"),  # some servers take -1 for no limit
    ("gen_ai.request.top_k", [], [-1, 0, 40], "warning"),
    ("gen_ai.request.presence_penalty", [], [-2.0, 2.0], "warning"),
    ("gen_ai.request.seed", [], [-7, 0], "warning")])
def test_numbers_that_their_quantity_cannot_have(key, wrong, right, level):
    for value in wrong:
        assert found({key: value}) == {(level, "out-of-range", key)}, value
    for value in right:
        assert found({key: value}) == set(), value


def test_numbers_of_a_request_that_failed_are_what_the_caller_asked_for():
    """A provider refuses a temperature of -1, and the span that says so is right."""
    failed = {"error.type": "400", "gen_ai.request.temperature": -1.0, CHOICES: 0}
    assert found(failed, error=True) == set()
    assert found({**failed, IN: -1}, error=True) == {("error", "out-of-range", IN)}


def test_every_count_of_the_conventions_is_known_as_one():
    conv = conventions()
    counts = [key for key, meta in conv["attributes"].items() if meta["type"] == "int" and "deprecated" not in meta and re.match("The (total )?number of ", meta["brief"])]
    assert len(counts) > 15 and {IN, OUT, "gen_ai.usage.cache_read.input_tokens"} <= set(counts)
    for key in counts:
        assert [f.code for f in lint([make_span("x", {"gen_ai.operation.name": "chat", key: -1})], conv).findings if f.attribute == key] == ["out-of-range"], key


@pytest.mark.parametrize(("parts", "whole"), [
    ({"gen_ai.usage.cache_read.input_tokens": 121}, IN), ({"gen_ai.usage.cache_write.input_tokens": 121}, IN), ({"gen_ai.usage.reasoning.output_tokens": 31}, OUT),
    ({"gen_ai.usage.audio.input_tokens": 200}, IN), ({"gen_ai.usage.image.output_tokens": 31}, OUT)])
def test_a_part_is_not_larger_than_the_whole(parts, whole):
    """Each of these "SHOULD be included in" the total."""
    assert found(parts) == {("error", "contradiction", whole)}
    assert found({key: value - 1 if value % 10 else 120 for key, value in parts.items()}) == set()  # all of them
    assert found({**parts, whole: None}) == {("warning", "missing-recommended", whole)}
    assert found({**parts, "gen_ai.provider.name": "cohere", "openai.api.type": None}) == set()  # the billed tokens stand in its totals


def test_a_total_that_is_too_small_is_one_finding():
    chat = make_span("chat gpt-x", {**GOOD_CHAT, IN: 10, "gen_ai.usage.audio.input_tokens": 20, "gen_ai.usage.cache_read.input_tokens": 30, "gen_ai.usage.text.input_tokens": 15})
    [finding] = lint_span(chat)[0]
    assert finding.message == f"{IN} is 10, and gen_ai.usage.cache_read.input_tokens, which is a part of it, is 30"
    assert finding.fix == f"record the total in {IN}, with all of its parts; some providers, such as Anthropic, count the cached tokens apart, and then they have to be added"
    [finding] = lint_span(make_span("chat gpt-x", {**GOOD_CHAT, OUT: 10, "gen_ai.usage.image.output_tokens": 20}))[0]
    assert finding.fix == f"record the total in {OUT}, with all of its parts"


def test_parts_of_a_part_are_compared_with_both():
    spent = {"gen_ai.usage.cache_read.input_tokens": 10, "gen_ai.usage.audio.input_tokens": 50, "gen_ai.usage.audio.cache_read.input_tokens": 20}
    assert found(spent) == {("error", "contradiction", "gen_ai.usage.cache_read.input_tokens")}
    assert found({**spent, "gen_ai.usage.cache_read.input_tokens": 20}) == set()


@pytest.mark.parametrize(("first", "said"), [
    (1200, "record seconds and not milliseconds: 1.2"), (2.5, "record the seconds from the start of the request to the first chunk"), (2.0, None), (2.2, None), (0.0, None), (0, None)])
def test_the_first_chunk_comes_before_the_last(first, said):
    """The span lasts two seconds, and the clocks of the two times may differ a little."""
    chat = Span("chat gpt-x", "client", {**GOOD_CHAT, STREAM: True, FIRST: first}, start=10**18, end=10**18 + 2 * 10**9)
    assert [(f.code, f.attribute, f.fix) for f in lint_span(chat)[0]] == ([("contradiction", FIRST, said)] if said else [])
    chat.start = chat.end = 0  # nobody knows how long it lasted
    assert lint_span(chat)[0] == []


def test_chunks_come_from_a_stream():
    assert found({FIRST: 0.5, STREAM: False}) == {("error", "contradiction", STREAM)}
    assert found({FIRST: 0.5, STREAM: True}) == found({STREAM: False}) == set()
    assert found({FIRST: 0.5}) == {("warning", "missing-conditional", STREAM)}  # "If and only if the request is streaming"
    assert found({FIRST: -0.5, STREAM: True}) == {("error", "out-of-range", FIRST)}


@pytest.mark.parametrize(("changes", "said"), [
    ({REASONS: ["stop", ""]}, ("warning", "wrong-value", REASONS)),
    ({REASONS: ["stop", "stop"], CHOICES: 1}, ("warning", "contradiction", REASONS)),
    ({REASONS: ["stop", "stop"], CHOICES: 2}, None),
    ({REASONS: ["stop"], CHOICES: 2}, None),  # a stream that was cut off may have fewer
    ({REASONS: ["stop", "stop"]}, None),
    ({REASONS: ["stop", "error"]}, None)])
def test_reasons_belong_to_choices(changes, said):
    assert found(changes) == ({said} if said else set())
    many = {**changes, "gen_ai.operation.name": "text_completion"}  # its choices come for each of the prompts
    assert found(many, name="text_completion gpt-x") == ({said} if said and said[1] == "wrong-value" else set())


def test_attributes_of_aws_bedrock_stand_on_its_spans():
    guardrail = {"aws.bedrock.guardrail.id": "g1"}
    assert found(guardrail) == {("warning", "contradiction", "gen_ai.provider.name")}
    assert found({**guardrail, "gen_ai.provider.name": "aws.bedrock"}) == set()
    assert ("error", "missing-required", "gen_ai.provider.name") in found({**guardrail, "gen_ai.provider.name": None})


def test_a_conversation_is_neither_the_trace_nor_the_session():
    def said(conversation, **more):
        chat = Span("chat gpt-x", "client", {**GOOD_CHAT, CONVERSATION: conversation, **{key.replace("__", "."): value for key, value in more.items()}}, trace_id=TRACE)
        return {(f.level, f.code, f.attribute) for f in lint_span(chat)[0]}

    assert said(TRACE) == said("0af76519-16cd-43dd-8448-eb211c80319c") == {("info", "trace-as-conversation", CONVERSATION)}
    assert said("s1", gen_ai__realtime_session__id="s1") == {("warning", "wrong-value", CONVERSATION)}
    assert said("c1", gen_ai__realtime_session__id="s1") == said("c1") == set()


@pytest.mark.parametrize(("address", "code"), [
    ("https://files.example/messages/1.json", None), ("s3://bucket/messages/1.json", None), ("file:///var/messages/1.json", None), ("https://bot@files.example/1", None),
    ("https://REDACTED:REDACTED@files.example/1", None), ("https://files.example/1?version=3&signed=no", None),
    ("messages/1.json", "wrong-value"), ("//files.example/1", "wrong-value"),
    ("https://files.example/1?X-Amz-Date=1&X-Amz-Signature=abc", "not-wanted"), ("https://files.example/1?X-Goog-Signature=abc", "not-wanted"),
    ("https://files.example/1?sv=2&sig=abc", "not-wanted"), ("https://bot:hunter2@files.example/1", "not-wanted")])
def test_addresses_of_recorded_messages(address, code):
    """An absolute URI, for which it is "NOT RECOMMENDED to embed credentials, such as signed URL query parameters"."""
    for key in ("gen_ai.input.messages_ref", "url.full"):
        findings = lint_span(make_span("chat gpt-x", {**GOOD_CHAT, key: address}))[0]
        assert [(f.level, f.code, f.attribute) for f in findings] == ([("warning", code, key)] if code else [])
        assert "hunter2" not in "".join(map(str, findings)) and "abc" not in "".join(map(str, findings))


def test_what_the_conventions_do_not_want():
    assert found({"gen_ai.conversation.compacted": False}) == {("warning", "not-wanted", "gen_ai.conversation.compacted")}
    assert found({"gen_ai.conversation.compacted": True}) == set()
    fetch = {"gen_ai.operation.name": "fetch_response", "gen_ai.provider.name": "openai", "gen_ai.response.id": "r1", "gen_ai.response.model": "gpt-x",
             "gen_ai.response.status": "completed", REASONS: ["stop"], "openai.api.type": "responses", "server.address": "api.openai.com", "server.port": 443}
    assert found({}, base=fetch, name="fetch_response") == set()
    assert found({IN: 5}, base=fetch, name="fetch_response") == {("warning", "not-wanted", IN)}  # the request itself has counted them
    assert found({"openai.api.type": "chat_completions"}, base=fetch, name="fetch_response") == {("warning", "wrong-value", "openai.api.type")}


def test_operations_of_mcp_spans():
    """gen_ai.operation.name "SHOULD be set to `execute_tool` when the operation describes a tool call and SHOULD NOT be set otherwise"."""
    def said(method, operation, name):
        attributes = {"mcp.method.name": method, "gen_ai.operation.name": operation, "gen_ai.tool.name": "search" if method == "tools/call" else None}
        return {(f.level, f.code) for f in lint_span(make_span(name, attributes))[0] if f.attribute == "gen_ai.operation.name"}

    assert said("tools/call", "execute_tool", "tools/call search") == said("tools/list", None, "tools/list") == set()
    assert said("tools/call", "chat", "tools/call search") == {("warning", "wrong-value")}
    assert said("tools/call", None, "tools/call search") == {("warning", "missing-recommended")}
    assert said("tools/list", "execute_tool", "tools/list") == {("warning", "not-wanted")}


def test_values_with_a_wrong_form_are_not_judged():
    """Nobody knows what they say, and one mistake is one finding."""
    assert found({IN: "-5"}) == {("error", "wrong-type", IN)} and found({IN: True}) == {("error", "wrong-type", IN)}
    assert found({FIRST: "1200", STREAM: False}) == {("error", "wrong-type", FIRST)}
    assert found({REASONS: "stop"}) == {("error", "wrong-type", REASONS)}


def test_names_of_providers_and_transports_from_earlier_versions():
    assert found({"gen_ai.provider.name": "gemini", "openai.api.type": None}) == {("warning", "outdated-value", "gen_ai.provider.name")}
    listed = {"mcp.method.name": "tools/list", "mcp.protocol.version": "2025-06-18", "mcp.session.id": "1", "network.transport": "stdio"}
    assert ("warning", "outdated-value", "network.transport") in found({}, base=listed, name="tools/list")
    assert ("warning", "outdated-value", "network.transport") not in found({"network.transport": "pipe"}, base=listed, name="tools/list")


def test_a_server_is_named_by_its_host_alone():
    """ "Server domain name ...; otherwise, IP address or Unix domain socket name." """
    for right in ("api.openai.com", "localhost", "10.1.2.80", "::1", "[::1]", "2001:db8::1", "::ffff:127.0.0.1", "fe80::1:80", "/tmp/my.sock", "@socket:12", "unix:/tmp/my.sock"):
        assert found({"server.address": right}) == set(), right
    for more in ("https://api.openai.com/v1", "http://127.0.0.1:8080", "api.openai.com:443", "localhost:11434", "127.0.0.1:80/"):
        assert found({"server.address": more}) == {("warning", "wrong-value", "server.address")}, more


def test_an_entrypoint_of_a_framework_is_an_operation():
    """The conventions allow names such as `invoke_{framework_entrypoint}`."""
    assert found({}, base={"gen_ai.operation.name": "invoke_flow", "gen_ai.agent.name": "bot"}, name="invoke_flow bot", kind="internal") == set()
    assert found({}, base={"gen_ai.operation.name": "run_flow"}, name="run_flow", kind="internal") == {("info", "custom-value", "gen_ai.operation.name")}


def test_a_span_may_be_named_after_what_an_outdated_attribute_holds():
    """Once the attribute has its right name, the name of the span is right as well."""
    flow = {"gen_ai.operation.name": "invoke_workflow", "gen_ai.workflow.name": "support"}
    outdated = ("warning", "deprecated-attribute", "gen_ai.workflow.name")
    assert found({}, base=flow, name="invoke_workflow support", kind="internal") == {outdated}
    assert found({}, base=flow, name="invoke_workflow", kind="internal") == {outdated, ("warning", "span-name", "name")}
    assert found({}, base={"gen_ai.operation.name": "invoke_workflow", "gen_ai.agent.name": "support"}, name="invoke_workflow support", kind="internal") == set()


# What only the whole trace tells ---------------------------------------------------------------


def tree(*spans):
    return lint(spans_from_otlp(trace([raw | more for raw, more in spans])))


def about_the_tree(report):
    return [(f.level, f.code, f.attribute, f.span_id) for f in report.findings if not f.code.startswith("missing-")]


def test_an_id_belongs_to_one_span():
    first, second = span("chat gpt-x", "1", None, 3, GOOD_CHAT), span("chat gpt-x", "1", None, 3, GOOD_CHAT)
    assert tree((first, {}), (second, {})).findings == []  # the same span, sent twice
    report = tree((first, {}), (second, {"startTimeUnixNano": "2", "endTimeUnixNano": "3"}))
    assert about_the_tree(report) == [("error", "broken-tree", "spanId", ident("1"))] and report.wrong == 1
    assert tree((first, {}), (second, {"startTimeUnixNano": "2", "endTimeUnixNano": "3", "traceId": TRACE})).findings == []  # another trace


def test_no_span_is_its_own_ancestor():
    spans = [(span("invoke_agent", short, parent, 1, {"gen_ai.operation.name": "invoke_agent"}), {}) for short, parent in (("a", "c"), ("b", "a"), ("c", "b"), ("d", "c"))]
    report = tree(*spans)
    assert about_the_tree(report) == [("error", "broken-tree", "parentSpanId", ident("a"))] and report.correctness < 100
    assert tree((span("x", "a", "a", 1, {}), {})).errors[0].message == "its parents lead back to the span itself"


def test_a_child_may_outlast_its_parent():
    """trace.proto lets a span end after its parent, which is what work in the background does."""
    parent, child = span("invoke_agent", "a", None, 1, {"gen_ai.operation.name": "invoke_agent"}), span("execute_tool search", "b", "a", 1, TOOL)
    assert about_the_tree(tree((parent, {}), (child, {"endTimeUnixNano": "900"}))) == []


def test_dropped_attributes_are_told():
    """Too long or too many: what seems to be missing may have been cut off by the SDK."""
    [said] = tree((span("chat gpt-x", "1", None, 3, GOOD_CHAT), {"droppedAttributesCount": 3})).findings
    assert (said.level, said.code) == ("info", "dropped-attributes") and "dropped 3 attributes" in said.message


def test_a_service_that_nobody_named():
    """"SDKs MUST fallback to `unknown_service:`" and the name of the program, which says nothing about the service."""
    chat = make_span("chat gpt-x", GOOD_CHAT)
    for name, missing in (("unknown_service:python", 1), ("unknown_service", 1), ("  ", 1), (5, 1), ("unknown", 0), ("bot", 0)):
        chat.resource = {"service.name": name}
        report = lint([chat])
        assert [f.code for f in report.findings] == ["missing-service-name"] * missing and report.missing == missing, name
