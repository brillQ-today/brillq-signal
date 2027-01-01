"""The picture and the report of this library, drawn from ordinary, empty, large and hostile data."""

import json
import re

import pytest
from test_report import EVIL, check
from test_signal import GOOD_CHAT

from brillq_signal import Span, lint, make_span, spans_from_otlp, visual
from brillq_signal.cli import main
from brillq_signal.demo import sample_trace


def both(spans):
    report = lint(spans)
    stage, html = visual.draw(report, spans), visual.html(report, spans)
    check(stage, html)
    return stage.svg("light"), html


def squares(picture, colour):
    """How many boxes have this fill."""
    return len(re.findall(rf'<rect class="f"[^>]* width="15" height="15" fill="var\(--{colour}\)"/>', picture))


@pytest.mark.parametrize(("state", "said", "scores", "notes"), [
    ("recorded", "15 of 24 attributes are missing, and 2 of 20 values are wrong.", ("47", "90"),
     ("no provider.name", "failed, and nobody knows why", "outdated name: system", "message text recorded", "start here",
      "gen_ai.system holds it: record gen_ai.provider.name = &quot;openai&quot; in its place")),
    ("text", "Nothing is missing, but 21 of 57 values are wrong.", ("100", "63"),
     ("wrong type: usage.input_tokens", "start here", "gen_ai.usage.input_tokens should be int, found string, on 3 spans", "record the whole number 4280")),
    ("right", "This trace is complete and correct.", ("100", "100"), ())])
def test_what_is_missing_and_what_is_wrong_are_drawn_apart(state, said, scores, notes):
    spans = spans_from_otlp(sample_trace(state))
    report = lint(spans)
    picture, html = both(spans)
    words = re.findall(r">([^<>]+)</text>", picture)
    assert visual.verdict(report)[0] == said and said in html
    assert [word for word in words if word.isdecimal()] == list(scores) and "Complete?" in words and "Correct?" in words
    assert all(any(note in word for word in words) for note in notes) and ("start here" in words) == (state != "right")
    shown = squares(picture, "redwash"), squares(picture, "greenwash")
    assert shown == (report.wrong + 1, report.values - report.wrong + 1)  # one more of each in the legend
    missing, wrong = html.index("What is missing"), html.index("What is there and wrong")
    assert ("missing-required" in html[missing:wrong]) == (state == "recorded")
    assert ("wrong-type" in html[wrong:]) == (state == "text") and "wrong-type" not in html[missing:wrong]


def test_a_trace_with_gaps_and_nothing_wrong():
    picture, _ = both([make_span("chat gpt-x", {k: v for k, v in GOOD_CHAT.items() if k != "gen_ai.response.id"})])
    assert "1 of 12 attributes are missing. What is there is right." in picture


def test_the_picture_names_the_repair_to_begin_with():
    """An error before a warning, and among the errors the one that is on most spans."""
    tool = {"gen_ai.operation.name": "execute_tool", "gen_ai.tool.name": "search"}
    misnamed = [make_span("search", tool, kind="internal")] * 3
    failed = [make_span("execute_tool search", tool, kind="internal", error=True)]
    no_text = [make_span("execute_tool search", {**tool, "gen_ai.tool.call.id": 7}, kind="internal")] * 2
    for spans, said, fix in ((misnamed, "span name should be", "name it &quot;execute_tool search&quot;"), ([*misnamed, *failed], "the span failed", "record the class of the exception"),
                             ([*misnamed, *failed, *no_text], "gen_ai.tool.call.id should be string, found int, on 2 spans", "record a text")):
        picture = visual.draw(lint(spans), spans).svg()
        below = picture[picture.index("start here"):]
        assert said in below and fix in below


def test_more_values_than_there_is_room_for():
    own = {f"gen_ai.our_own_{i}": i for i in range(40)}
    picture, _ = both([make_span("chat", {**GOOD_CHAT, **own})])
    assert squares(picture, "redwash") == 2 and "+43" in picture  # 18 of the 61 values are drawn, the wrong one first


def test_no_spans_a_loop_of_parents_and_a_long_trace():
    assert "Nothing in these traces can be judged." in both([])[0]
    both([make_span("GET /", {"gen_ai.agent.name": 5})])
    both([make_span("dream", {"gen_ai.operation.name": "dream"})])  # an operation of one's own, of which nothing is asked
    chat = {"gen_ai.operation.name": "chat"}
    both([Span("a" + EVIL, "client", chat, {}, "1", "2", "t", True), Span("b", "client", chat, {}, "2", "1", "t")])
    picture, html = both([Span(f"s{i}", "client", chat, {}, str(i), str(i // 3) if i else "", "t") for i in range(1500)])
    assert "more; the JSON output" in html and "9 of 1,500 spans are shown" in picture


def test_check_saves_the_report(tmp_path, capsys):
    (tmp_path / "t.json").write_text(json.dumps(sample_trace("recorded")), encoding="utf-8")
    assert main(["check", str(tmp_path / "t.json"), "--json", "--report", str(tmp_path / "r.html")]) == 1
    json.loads(capsys.readouterr().out)
    assert "llm_call" in (tmp_path / "r.html").read_text(encoding="utf-8")
