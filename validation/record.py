"""Records the spans of spans.jsonl.xz again.

    python validation/record.py FILE [--work DIR]    # needs git, uv and about 12 GB; takes about 20 minutes

It fetches four projects at a pinned commit, installs every instrumentation in an environment of its own with the
packages that existed on the day of the recording, and runs its test suite. The suites replay recorded answers of real
providers or use stand-ins. No model is called, and a proxy that does not exist keeps every other request on the machine.
"""

from __future__ import annotations

import argparse
import json
import lzma
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
DAY = "2026-12-31T00:00:00Z"  # packages published later are not installed
PYTHON = "3.12"
SOURCES = {
    "otel": ("https://github.com/open-telemetry/opentelemetry-python-genai", "45f250eb039029e5594a8cb6b4805de3ea8acc38"),
    "openllmetry": ("https://github.com/traceloop/openllmetry", "a99820885e2b661d5acc1d0b5f5f1e924e7c83a5"),
    "logfire": ("https://github.com/pydantic/logfire", "7ae06b660e3ba4716f45582125f896f6be206553"),
    "pydantic-ai": ("https://github.com/pydantic/pydantic-ai", "c7a768c6d8330c1980c7fa135e1fa349c45ef833"),
}
LOGFIRE = ("anthropic", "anthropic_bedrock", "claude_agent_sdk", "claude_sdk", "dspy", "google_genai", "langchain", "litellm",
           "llm_request_errors", "llm_usage_attributes", "mcp_v2", "openai", "openai_agents", "openai_agents_mcp",
           "openai_stream_errors", "pydantic_ai", "pydantic_ai_mcp")
PYDANTIC_AI = ("tests", "tests/models", "tests/models/*", "tests/realtime", "tests/providers", "tests/providers/*", "tests/pax")
PREFIX = "opentelemetry-instrumentation-"
# No suite may report to its maintainers or reach a service.
NOWHERE = {"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9", "ALL_PROXY": "http://127.0.0.1:9", "NO_PROXY": "localhost,127.0.0.1"}
QUIET = {**NOWHERE, **{name.lower(): value for name, value in NOWHERE.items()},
         "LOGFIRE_SEND_TO_LOGFIRE": "false", "TRACELOOP_TELEMETRY": "false", "AGNO_TELEMETRY": "false",
         "CREWAI_DISABLE_TELEMETRY": "true", "HAYSTACK_TELEMETRY_ENABLED": "false", "DO_NOT_TRACK": "1"}


def run(command: list[str | Path], where: Path, log: Path, **env: str) -> int:
    clean = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"}
    with log.open("a", encoding="utf-8") as file:
        try:
            return subprocess.run([str(part) for part in command], cwd=where, stdout=file, stderr=file, timeout=1800,
                                  env={**clean, **env}, check=False).returncode
        except subprocess.TimeoutExpired:
            return -1


def fetch(name: str, work: Path) -> Path:
    address, commit = SOURCES[name]
    target = work / name
    if not (target / ".git").exists():
        target.mkdir(parents=True, exist_ok=True)
        for command in (["git", "init", "-q"], ["git", "fetch", "-q", "--depth", "1", address, commit], ["git", "checkout", "-q", "FETCH_HEAD"]):
            subprocess.run(command, cwd=target, check=True)
    return target


def record(name: str, where: Path, python: Path, tests: list[str], work: Path) -> list[dict[str, object]]:
    """Runs one suite. Failing tests are no obstacle, because their spans count as well."""
    out, log = work / f"{name}.jsonl", work / f"{name}.log"
    out.unlink(missing_ok=True)
    code = run([python, "-m", "pytest", "-q", "-p", "record_spans", "-p", "no:cacheprovider", *tests], where, log,
               RECORD_SPANS_TO=str(out), PYTHONPATH=str(HERE), **QUIET)
    rows = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()] if out.exists() else []
    print(f"{name}: {len(rows)} spans (pytest ended with {code})", flush=True)
    return [{"package": name, **row} for row in rows]


def otel(folder: Path, work: Path) -> list[dict[str, object]]:
    name, tests = "otel-" + folder.name.removeprefix(PREFIX), folder / "tests"
    if not (tests / "requirements.latest.txt").exists():
        return []
    root, python, log = folder.parent.parent, work / "venv" / name / "bin/python", work / f"{name}.log"
    override = ["--override", tests / "overrides.txt"] if (tests / "overrides.txt").exists() else []
    if run(["uv", "venv", "-q", "--clear", "--python", PYTHON, python.parent.parent], root, log) or run(
            ["uv", "pip", "install", "-q", "--python", python, "--exclude-newer", DAY, "-r", tests / "requirements.latest.txt",
             "pytest>=8", "pytest-asyncio>=0.24", "pytest-vcr>=1.0.2", "pyyaml", "-e", "util/opentelemetry-test-util-genai", *override],
            root, log):
        print(f"{name}: could not be installed", flush=True)
        return []
    return record(name, root, python, [str(tests)], work)


def openllmetry(folder: Path, work: Path) -> list[dict[str, object]]:
    name, log = "openllmetry-" + folder.name.removeprefix(PREFIX), work / f"openllmetry-{folder.name.removeprefix(PREFIX)}.log"
    if not (folder / "tests").exists():
        return []
    if run(["uv", "sync", "-q", "--frozen", "--all-groups", "--all-extras", "--python", PYTHON], folder, log):
        print(f"{name}: could not be installed", flush=True)
        return []
    return record(name, folder, folder / ".venv/bin/python", ["-p", "no:sugar", "tests"], work)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path, help="where to write the spans, such as validation/spans.jsonl.xz")
    parser.add_argument("--work", type=Path, default=HERE / ".cache/record", help="where the projects are installed")
    args = parser.parse_args()
    work = args.work.resolve()
    folders = {name: fetch(name, work) for name in SOURCES}
    with ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(otel, folder, work) for folder in sorted((folders["otel"] / "instrumentation").glob("opentelemetry-*"))]
        jobs += [pool.submit(openllmetry, folder, work)
                 for folder in sorted((folders["openllmetry"] / "packages").iterdir()) if folder.name.startswith(PREFIX) or folder.name == "traceloop-sdk"]
        shared = {name: pool.submit(run, ["uv", "sync", "-q", "--frozen", "--python", PYTHON], folders[name], work / f"{name}.log")
                  for name in ("logfire", "pydantic-ai")}
        if any(job.result() for job in shared.values()):
            print("Logfire or Pydantic AI could not be installed")
        logfire, pydantic_ai = folders["logfire"], folders["pydantic-ai"]
        jobs += [pool.submit(record, f"logfire-{part}", logfire, logfire / ".venv/bin/python", [f"tests/otel_integrations/test_{part}.py"], work)
                 for part in LOGFIRE]
        about_spans = [str(path.relative_to(pydantic_ai)) for pattern in PYDANTIC_AI for path in sorted(pydantic_ai.glob(f"{pattern}/test_*.py"))
                       if any(word in path.read_text(encoding="utf-8") for word in ("capfire", "CaptureLogfire"))]
        jobs.append(pool.submit(record, "pydantic-ai", pydantic_ai, pydantic_ai / ".venv/bin/python", about_spans, work))
        rows = [row for job in jobs for row in job.result()]
    distinct: dict[str, dict[str, object]] = {}  # spans that are the same are kept once, with their number
    for row in rows:
        key = json.dumps({name: value for name, value in row.items() if name != "test"}, ensure_ascii=False, sort_keys=True)
        distinct.setdefault(key, {**row, "times": 0})["times"] += 1  # type: ignore[operator]
    lines = sorted(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in distinct.values())
    args.file.write_bytes(lzma.compress("\n".join(lines).encode() + b"\n", preset=9 | lzma.PRESET_EXTREME))
    print(f"{len(rows)} spans, {len(distinct)} of them different, from {len({row['package'] for row in rows})} packages")
    return 0


if __name__ == "__main__":
    sys.exit(main())
