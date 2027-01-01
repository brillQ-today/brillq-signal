"""The traces in examples/ say what the README shows of them."""

import json
import re
from pathlib import Path

import pytest
from test_signal import GOOD_CHAT

from brillq_signal import conventions, lint, load_spans, spans_from_otlp
from brillq_signal.cli import main

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")


def example(name):
    return ROOT / "examples" / f"{name}.json"


@pytest.mark.parametrize(("name", "code"), [("complete-but-wrong", 1), ("usual-mistakes", 1), ("older-version", 0)])
def test_the_readme_shows_the_real_output(name, code, capsys):
    options, shown = re.search(rf"(?s)```text\n\$ brillq-signal check examples/{name}\.json(.*?)\n(.*?)```", README).groups()
    assert main(["check", str(example(name)), *options.split()]) == code
    assert capsys.readouterr().out == shown


def test_the_lines_for_python_in_the_readme(tmp_path, monkeypatch, capsys):
    of_a_file, of_a_test = (next(lines for lines in re.findall(r"(?s)```python\n(.*?)```", README) if word in lines) for word in ("load_spans(", "make_span("))
    monkeypatch.chdir(tmp_path)
    for name, said in (("usual-mistakes", "88.4 90.0\nopenai.chat gen_ai.request.max_tokens gen_ai.request.max_tokens should be int, found string record the whole number 1024,"),
                       ("older-version", "100.0 100.0\n[Finding(level='warning', code='deprecated-attribute', message='gen_ai.system is deprecated',")):
        (tmp_path / "traces.json").write_bytes(example(name).read_bytes())
        exec(of_a_file, {})
        assert capsys.readouterr().out.startswith(said)
    names = {"recorded_attributes": GOOD_CHAT}
    exec(of_a_test, names)
    names["test_my_chat_span"]()


def test_the_older_trace_is_right_by_the_later_version_after_the_repairs():
    text = example("older-version").read_text(encoding="utf-8")
    assert len(lint(spans_from_otlp(json.loads(text)), conventions("1.40")).findings) == 3
    for old, new in (('"gen_ai.system"', '"gen_ai.provider.name"'), ('"attributes": [\n', '"attributes": [{"key": "openai.api.type", "value": {"stringValue": "responses"}},\n')):
        assert text.count(old) == 1
        text = text.replace(old, new)
    report = lint(spans_from_otlp(json.loads(text)), conventions("1.40"))
    assert (report.completeness, report.correctness, report.findings) == (100, 100, [])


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
