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
    assert findings({"gen_ai.operation.name": "translate"})["unknown-operation"].level == "warning"
    assert not {"custom-value", "enum-case", "unknown-operation"} & set(findings({}))


def test_the_demo_only_names_problems_that_are_in_its_trace(capsys):
    assert demo.run() == 0
    said = capsys.readouterr().out
    for words in ("belongs to no provider", "deprecated", "cost of this ticket", "no error.type", "named freely",
                  "recorded in the trace", "belong to no service"):
        assert words in said
