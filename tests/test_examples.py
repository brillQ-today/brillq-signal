"""The traces in examples/ say what the README shows of them."""

import json
import re
from pathlib import Path

import pytest

from brillq_signal import lint, load_spans, spans_from_otlp
from brillq_signal.cli import main

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def example(name):
    return ROOT / "examples" / f"{name}.json"


@pytest.mark.parametrize("name", ["complete-but-wrong", "usual-mistakes"])
def test_the_readme_shows_the_real_output(name, capsys):
    shown = re.search(rf"(?s)```text\n\$ brillq-signal check examples/{name}\.json\n(.*?)```", README)[1]
    assert main(["check", str(example(name))]) == 1
    assert capsys.readouterr().out == shown


def test_a_trace_can_be_complete_and_wrong(capsys):
    report = lint(load_spans(example("complete-but-wrong")))
    assert (report.completeness, report.missing, report.correctness, report.wrong) == (100, 0, 75, 4)
    assert {(finding.level, finding.code) for finding in report.findings} == {("error", "wrong-type")}

    text = example("complete-but-wrong").read_text(encoding="utf-8")
    numbers = re.sub(r'(tokens", "value": )\{"stringValue": ("\d+")\}', r'\1{"intValue": \2}', text)
    right = numbers.replace(r'{"stringValue": "[\"stop\"]"}', '{"arrayValue": {"values": [{"stringValue": "stop"}]}}')
    report = lint(spans_from_otlp(json.loads(right)))
    assert (report.completeness, report.correctness, report.findings) == (100, 100, [])


def test_each_score_has_a_limit_of_its_own(tmp_path, capsys):
    span = json.loads(example("usual-mistakes").read_text(encoding="utf-8"))
    spans = span["resourceSpans"][0]["scopeSpans"][0]["spans"]
    spans[:] = spans[3:]  # the model call that is right
    spans[0]["attributes"] = [each for each in spans[0]["attributes"] if each["key"] != "gen_ai.response.id"]
    (tmp_path / "trace.json").write_text(json.dumps(span), encoding="utf-8")
    check = ["check", str(tmp_path / "trace.json")]
    assert main([*check, "--min-completeness", "90", "--min-correctness", "100"]) == 0
    assert "correctness 100/100" in capsys.readouterr().out
    assert main([*check, "--min-completeness", "99"]) == 1
