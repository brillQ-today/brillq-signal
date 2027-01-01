"""The programs in examples/frameworks with the real frameworks, and what the README says of them. A provider on this
machine answers in the place of OpenAI and Google, so nothing is sent anywhere and every run gives the same spans.

The frameworks are in the dependency groups frameworks and google-adk of pyproject.toml. On GitHub a job of its own
installs them. Where a package is not installed its test is skipped; where it is, the example has to run."""

import json
import os
import re
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import provider
import pytest

ROOT = Path(__file__).resolve().parent.parent
README = (ROOT / "README.md").read_text(encoding="utf-8")
RUN = "import json, runpy, sys; checker = runpy.run_path(sys.argv[1])['checker']; print(json.dumps(checker.report().to_dict()))"
# The package whose version the README names, and the one that makes the spans when that is another.
FRAMEWORKS = {
    "pydantic_ai_agent": ("pydantic-ai-slim",),
    "openai_agents_agent": ("openai-agents", "opentelemetry-instrumentation-genai-openai-agents"),
    "langchain_agent": ("langchain", "opentelemetry-instrumentation-genai-langchain"),
    "langsmith_agent": ("langsmith", "langchain"),
    "llama_index_agent": ("llama-index-core", "opentelemetry-instrumentation-genai-llama-index"),
    "agent_framework_agent": ("agent-framework-core", "agent-framework-openai"),
    "google_adk_agent": ("google-adk",),
    "strands_agent": ("strands-agents",),
}


@pytest.fixture(scope="module")
def surroundings():
    server, environment = provider.start()
    yield {**os.environ, **environment}
    server.shutdown()
    server.server_close()


def test_the_readme_names_every_program_with_the_version_that_is_installed():
    """Without the frameworks, so that whoever raises a version sees at once that the table has to follow."""
    groups = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert {file.stem for file in (ROOT / "examples" / "frameworks").glob("*.py")} == FRAMEWORKS.keys()
    for name, (package, *_) in FRAMEWORKS.items():
        [pinned] = re.findall(rf'"{package}(?:\[\w+\])?==(\d+\.\d+)', groups)
        assert f"examples/frameworks/{name}.py) {pinned} |" in README, (package, pinned)  # in the package for PyPI the links are whole addresses


def lacks(report):
    """What the findings are about, as the README lists it."""
    lines = []
    for about in ("missing", "wrong"):
        names = sorted({finding["attribute"] for finding in report["findings"] if finding["about"] == about})
        if names:
            lines.append(f"{about}: " + ", ".join(f"{name} of the span" if name in ("name", "kind", "status") else f"`{name.removeprefix('gen_ai.')}`" for name in names))
    return "<br>".join(lines)


@pytest.mark.parametrize("name", FRAMEWORKS)
def test_the_readme_says_what_the_spans_of_the_framework_lack(name, surroundings):
    try:
        first, *_ = [version(package) for package in FRAMEWORKS[name]]
    except PackageNotFoundError as error:
        pytest.skip(f"{error.name} is not installed")
    file = ROOT / "examples" / "frameworks" / f"{name}.py"
    done = subprocess.run([sys.executable, "-c", RUN, str(file)], env=surroundings, capture_output=True, text=True, encoding="utf-8", check=False, timeout=300)
    assert done.returncode == 0, done.stderr
    *shown, last = done.stdout.splitlines()
    report = json.loads(last)
    assert report["genai_spans"] >= 4 and {"gen_ai.client.inference", "gen_ai.execute_tool"} <= report["by_type"].keys(), "two calls of the model, the tool and the agent"
    cells = f"{report['completeness']:g} | {report['correctness']:g} | {lacks(report)}"
    row = re.search(rf"^\| \[[^]]+\]\(\S*examples/frameworks/{name}\.py\) {re.escape('.'.join(first.split('.')[:2]))} \| (.*) \|$", README, re.M)
    assert row and row[1] == cells, cells
    if name == "pydantic_ai_agent":
        assert f"```python\n{file.read_text(encoding='utf-8').split(chr(10), 2)[2]}```" in README and f"```text\n{chr(10).join(shown)}\n```" in README
