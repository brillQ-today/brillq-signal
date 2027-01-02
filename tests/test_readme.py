"""The Python examples of the README and of the skill run as they are printed."""

import logging
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def blocks(name):
    """The Python code of a document, without the indentation of a list."""
    found = re.findall(r"(?ms)^( *)```python\n(.*?)^ *```", (ROOT / name).read_text(encoding="utf-8"))
    return [re.sub(rf"(?m)^{indent}", "", code) for indent, code in found]


def test_the_examples_without_the_sdk(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "traces.json").write_bytes((ROOT / "examples" / "usual-mistakes.json").read_bytes())
    check, own = (next(code for code in blocks("README.md") if word in code) for word in ("load_spans(", "def test_my_chat_span"))
    exec(check, {})
    scores, *errors = capsys.readouterr().out.splitlines()
    assert scores == "88.4 90.0" and len(errors) == 5
    names = {"recorded_attributes": {"gen_ai.operation.name": "chat", "gen_ai.provider.name": "openai", "gen_ai.request.model": "gpt-x"}}
    exec(own, names)
    names["test_my_chat_span"]()
    del names["recorded_attributes"]["gen_ai.provider.name"]
    with pytest.raises(AssertionError):
        names["test_my_chat_span"]()


@pytest.mark.parametrize("document", ["README.md", "skills/brillq-signal/SKILL.md"])
def test_the_checker_looks_at_a_program_while_it_runs(document, capsys):
    provider = pytest.importorskip("opentelemetry.sdk.trace").TracerProvider()
    client = pytest.importorskip("opentelemetry.trace").SpanKind.CLIENT

    def run_the_agent():
        with provider.get_tracer("shop").start_as_current_span("chat gpt-x", kind=client, attributes={"gen_ai.operation.name": "chat"}):
            pass

    with pytest.raises(AssertionError):
        exec(blocks(document)[0], names := {"provider": provider, "run_the_agent": run_the_agent})
    assert [error.attribute for error in names["checker"].report().errors][:1] == ["gen_ai.provider.name"]
    if document == "README.md":
        exec(blocks(document)[1], names)
        assert names["checker"].report().spans == 0 and logging.getLogger("telemetry")
    provider.shutdown()
