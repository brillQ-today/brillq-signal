"""The picture and the report of this library, drawn from ordinary, empty, large and hostile data."""

import json

from test_report import EVIL, check

from brillq_signal import visual
from brillq_signal.cli import main
from brillq_signal.demo import sample_trace
from brillq_signal.lint import Span, lint, spans_from_otlp


def both(spans):
    report = lint(spans)
    stage, html = visual.draw(report, spans), visual.html(report, spans)
    check(stage, html)
    return stage.svg("light"), html


def test_the_score_the_spans_and_the_gaps():
    picture, html = both(spans_from_otlp(sample_trace(fixed=False)))
    assert "out of 100" in picture and "llm_call" in picture
    assert "gen_ai.provider.name" in html


def test_a_complete_trace():
    picture, _ = both(spans_from_otlp(sample_trace(fixed=True)))
    assert "errors to fix" not in picture


def test_no_spans_a_loop_of_parents_and_a_long_trace():
    both([])
    chat = {"gen_ai.operation.name": "chat"}
    both([Span("a" + EVIL, "client", chat, {}, "1", "2", "t", True), Span("b", "client", chat, {}, "2", "1", "t")])
    _, html = both([Span(f"s{i}", "client", chat, {}, str(i), str(i // 3) if i else "", "t") for i in range(1500)])
    assert "more; the JSON output" in html


def test_check_saves_the_report(tmp_path, capsys):
    (tmp_path / "t.json").write_text(json.dumps(sample_trace(fixed=False)), encoding="utf-8")
    assert main(["check", str(tmp_path / "t.json"), "--json", "--report", str(tmp_path / "r.html")]) == 1
    json.loads(capsys.readouterr().out)
    assert "llm_call" in (tmp_path / "r.html").read_text(encoding="utf-8")
