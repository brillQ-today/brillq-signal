"""Cases at the edge: attributes without a name, and values the conventions leave open."""

from test_signal import GOOD_CHAT, attr, span, trace

from brillq_signal import demo, lint, spans_from_otlp


def findings(attributes):
    data = trace([span("chat gpt-x", "1", None, 3, {**GOOD_CHAT, **attributes})])
    return {finding.code: finding for finding in lint(spans_from_otlp(data)).findings}


def test_an_attribute_without_a_name_is_skipped():
    data = trace([span("chat gpt-x", "1", None, 3, GOOD_CHAT)])
    data["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["attributes"] += [{"value": {"stringValue": "lost"}}, attr("team", "a")]
    (read,) = spans_from_otlp(data)
    assert read.attributes == {**GOOD_CHAT, "team": "a"}


def test_values_the_conventions_do_not_list():
    own = findings({"gen_ai.provider.name": "our-own-gateway"})
    assert own["custom-value"].level == "info" and "our-own-gateway" in own["custom-value"].message
    assert findings({"gen_ai.provider.name": "OpenAI"})["enum-case"].level == "warning"
    assert not {"custom-value", "enum-case", "unknown-operation"} & set(findings({}))


def test_an_operation_of_ones_own_is_no_mistake_and_a_misspelt_one_is():
    """ "If one of them applies, then the respective value MUST be used; otherwise, a custom value MAY be used." """
    for own in ("rerank", "translate", "speech", "chat_completion", "image_generation"):
        found = findings({"gen_ai.operation.name": own})
        assert found["custom-value"].level == "info" and "nothing is asked" in found["custom-value"].message and "unknown-operation" not in found
    for misspelt, meant in {"excute_tool": "execute_tool", "executeTool": "execute_tool", "embedding": "embeddings", "invoke agent": "invoke_agent", "chats": "chat"}.items():
        found = findings({"gen_ai.operation.name": misspelt})
        assert (found["unknown-operation"].level, found["unknown-operation"].fix) == ("warning", f'record "{meant}"') and "custom-value" not in found


def test_the_name_of_a_span_follows_from_the_operation_that_is_meant():
    """Otherwise the repair of the one finding would lead to the next."""
    for name, wrong in {"chat gpt-x": {"enum-case"}, "Chat gpt-x": {"enum-case", "span-name"}}.items():
        report = lint(spans_from_otlp(trace([span(name, "1", None, 3, {**GOOD_CHAT, "gen_ai.operation.name": "Chat"})])))
        assert {f.code for f in report.findings} == wrong


def test_the_demo_only_names_problems_that_are_in_its_trace(capsys):
    assert demo.run() == 0
    said = capsys.readouterr().out
    for words in ("belongs to no provider", "deprecated", "cost of this ticket", "no error.type", "named freely",
                  "recorded in the trace", "belong to no service"):
        assert words in said
