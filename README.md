<p align="center">
  <img src="docs/banner.png" alt="brillQ Signal" width="100%">
</p>

<p align="center">
  <b>Can your agent traces say what a run cost and why it failed?</b>
</p>

<p align="center">
  <img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white">
  <a href="LICENSE"><img alt="Licence: Apache 2.0" src="https://img.shields.io/badge/licence-Apache%202.0-D22128?logo=apache&logoColor=white"></a>
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-2EA043">
  <img alt="Tested on Linux, macOS and Windows" src="https://img.shields.io/badge/tested%20on-Linux%20%C2%B7%20macOS%20%C2%B7%20Windows-0969DA?logo=githubactions&logoColor=white">
  <img alt="conventions: OpenTelemetry GenAI" src="https://img.shields.io/badge/conventions-OpenTelemetry%20GenAI-1B9AAA">
</p>

<p align="center">
  <a href="#-what-it-does">What it does</a> ·
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-usage">Usage</a> ·
  <a href="#-agent-skill">Agent Skill</a>
</p>

<p align="center">
  <sub>Python library and command line tool by <a href="https://brillq.today">brillQ</a></sub>
</p>

## 💡 In plain words

Agent systems are instrumented with OpenTelemetry so that a dashboard can show what each run cost, how long it took and where it failed. That only works when the traces follow the OpenTelemetry GenAI semantic conventions. In practice they mix old and new attribute names, miss token counts, record failures without an error type, name spans freely, and sometimes record whole conversations without anyone deciding to.

brillQ Signal checks exported traces against the conventions, span by span: required and recommended attributes, their types and values, deprecated names with their replacements, span names and kinds, errors, recorded message content and the structure of the trace. It ends with a coverage score from 0 to 100, so the quality of instrumentation can be tracked and enforced in CI.

Use it before a cost report, a dashboard or an incident review depends on your traces.

## ✨ What it does

What it checks in every GenAI span:

- 📋 required and recommended attributes for each span type (inference, embeddings, retrieval, agent creation and invocation, tool execution, planning, memory, MCP, A2A), including provider-specific rules for OpenAI, Anthropic, AWS Bedrock and Azure;
- 🔤 attribute types and well-known values (`OpenAI` instead of `openai` is reported);
- 🗓️ deprecated attributes, with their replacements;
- ❓ attribute names that are not in the conventions, with the likely intended name;
- 🏷️ span names (`chat gpt-x`, `execute_tool search`) and span kinds;
- ❌ failed spans without `error.type`;
- 🔒 recorded message content (`gen_ai.input.messages` and similar), as a privacy note;
- 🌳 trace structure: spans whose parent is missing, tool spans outside any agent, resources without `service.name`.

It ends with a coverage score from 0 to 100 (60% required attributes, 40% recommended ones), so instrumentation quality can be tracked and enforced in CI.

The conventions are bundled as data generated from the official [semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai) repository, release v0.1.0 (127 attributes, 17 span types, 11 provider refinements). `tools/build_conventions.py` regenerates the data for a newer release.

## 🚀 Quick start

<p align="center">
  <img src="docs/demo.gif" alt="brillq-signal demo: the command is typed, then its real output appears" width="100%">
</p>

```bash
pip install brillq-signal
brillq-signal demo
```

That is all it takes to see it work. The demo runs in about a second on built-in sample data, with no API key, no network and no configuration, and the animation above shows its real output. Both traces are examples; they are checked against the conventions bundled with the tool. If the command is not found, `python -m brillq_signal demo` does the same.

## 📦 Install

```bash
pip install brillq-signal
```

Python 3.10 or newer, no dependencies.

Run `brillq-signal` without arguments for an overview and `brillq-signal --help` for every option. Output is coloured on a terminal (set `NO_COLOR=1` to switch that off). Wrong input gets a one-line message and exit code 2, not a traceback.

## 📖 Usage

Export traces as OTLP JSON (for example with the OpenTelemetry Collector `file` exporter), then:

```bash
brillq-signal check traces.json
brillq-signal check traces.json --markdown
brillq-signal check traces/*.json --strict --min-coverage 80   # for CI
brillq-signal conventions                                        # span types and name templates
```

Example output:

```text
5 spans, 4 GenAI spans, coverage 88/100, 3 errors, 4 warnings (conventions v0.1.0).
  gen_ai.client.inference: 1
  gen_ai.execute_tool: 2
  gen_ai.invoke_agent.internal: 1
ERROR   wrong-type: [openai.chat] gen_ai.request.max_tokens should be int, found string
WARNING deprecated-attribute: [openai.chat] gen_ai.system is deprecated; use gen_ai.provider.name
WARNING unknown-attribute: [openai.chat] gen_ai.usage.input_token is not in the conventions; did you mean gen_ai.usage.input_tokens?
ERROR   missing-required: [openai.chat] gen_ai.provider.name is required on gen_ai.client.inference spans
WARNING missing-recommended: [openai.chat] gen_ai.usage.input_tokens is recommended on gen_ai.client.inference spans
WARNING span-name: [openai.chat] span name should be 'chat gpt-x'
ERROR   missing-error-type: [execute_tool lookup] the span failed (status ERROR) but has no error.type
```

Exit code 1 when there are errors (with `--strict` also warnings) or the coverage is below `--min-coverage`.

### In the tests of your own instrumentation

```python
from brillq_signal import lint_span, make_span

def test_my_chat_span():
    span = make_span("chat gpt-x", recorded_attributes, kind="client")
    findings, _ = lint_span(span)
    assert [f for f in findings if f.level == "error"] == []
```

## 🤖 Agent Skill

`skills/brillq-signal/SKILL.md` teaches a coding agent to check and fix the GenAI instrumentation of a project. Copy the folder into your agent's skills directory.

## ⚠️ Limitations

- Conditional requirements are checked where the condition can be read from the span (an error status, `server.address` set); the others cannot be judged from telemetry alone and are not reported.
- Events and metrics are not checked yet, only spans.
- The conventions are still in development upstream; the bundled data follows release v0.1.0.

## 📄 Licence

Apache License 2.0. Copyright 2026 brillQ sp. z o.o. The bundled conventions data is derived from the OpenTelemetry semantic conventions, Apache License 2.0, copyright The OpenTelemetry Authors.

Contact: hello@brillq.today

## 🔗 Links

- [brillq.today](https://brillq.today)
- [PyPI](https://pypi.org/project/brillq-signal/)
- [OpenTelemetry GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai)
