<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/result-dark.svg">
    <img src="docs/result-light.svg" alt="A trace of a support agent: on each span the attributes that are missing and the values that are wrong, with a score for each" width="100%">
  </picture>
</p>

<h1 align="center">brillQ Signal</h1>

<p align="center"><b>Can your agent traces say what a run cost and why it failed?</b></p>

<p align="center">
  <a href="https://github.com/brillQ-today/brillq-signal/actions/workflows/ci.yml"><img alt="Status of the tests on Linux, macOS and Windows" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-signal/ci.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=tests%20on%20Linux%20%C2%B7%20macOS%20%C2%B7%20Windows"></a>
  <a href="https://github.com/brillQ-today/brillq-signal/tree/coverage"><img alt="Share of the code that the tests run" src="https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2FbrillQ-today%2Fbrillq-signal%2Fcoverage%2Fbadge.json&style=flat-square&labelColor=2A2F35"></a>
  <a href="validation/README.md"><img alt="Status of the measurement on data made by others" src="https://img.shields.io/github/actions/workflow/status/brillQ-today/brillq-signal/validation.yml?branch=main&style=flat-square&labelColor=2A2F35&logo=github&logoColor=white&label=measured%20on%20data%20of%20others"></a>
  <br>
  <img alt="Python 3.10 or newer" src="https://img.shields.io/badge/python-3.10%2B-C9971C?style=flat-square&labelColor=2A2F35&logo=python&logoColor=white">
  <img alt="No dependencies" src="https://img.shields.io/badge/dependencies-none-C9971C?style=flat-square&labelColor=2A2F35">
  <a href="https://github.com/brillQ-today/brillq-signal/tree/conventions"><img alt="Conventions: OpenTelemetry GenAI, read again every week" src="https://img.shields.io/badge/conventions-OpenTelemetry%20GenAI-C9971C?style=flat-square&labelColor=2A2F35"></a>
  <a href="LICENSE"><img alt="Licence: Apache 2.0" src="https://img.shields.io/badge/licence-Apache%202.0-C9971C?style=flat-square&labelColor=2A2F35"></a>
</p>

<p align="center">
  <a href="#-quick-start">Quick start</a> ·
  <a href="#-complete-is-not-correct">Complete or correct</a> ·
  <a href="#-every-result-is-a-picture">Pictures and reports</a> ·
  <a href="#-side-by-side">Side by side</a> ·
  <a href="#-measured-on-data-made-by-others">Measured</a> ·
  <a href="#-usage">Usage</a> ·
  <a href="#-the-brillq-family">The brillQ family</a>
</p>

<table>
  <tr>
    <td width="50%" valign="top"><b>📋 Checks every GenAI span</b><br>Attributes, types, values, names, kinds, errors and message content, by the official conventions.</td>
    <td width="50%" valign="top"><b>🗓️ Knows the old names</b><br>Deprecated and misspelled attributes come with the name that replaces them.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><b>🔒 Finds recorded conversations</b><br>Message content that lands in the trace is reported before it becomes a privacy problem.</td>
    <td width="50%" valign="top"><b>📈 Two scores for CI</b><br>What is missing and what is wrong, each from 0 to 100, so good instrumentation stays good.</td>
  </tr>
</table>

## 🚀 Quick start

```bash
pip install git+https://github.com/brillQ-today/brillq-signal
brillq-signal demo
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/demo-dark.svg">
    <img src="docs/demo-light.svg" alt="brillq-signal demo: the command is typed, then its real output appears" width="100%">
  </picture>
</p>

The demo runs in about a second on built-in sample data, with no API key, no network and no configuration, and the animation shows its real output. The three traces are examples; they are checked against the conventions bundled with the tool. If the command is not found, `python -m brillq_signal demo` does the same.

## 📐 Complete is not correct

Every trace gets two scores, because they answer two questions:

| | The question | What lowers it |
|---|---|---|
| **Completeness** | Is everything there that the conventions ask for? | an attribute that is missing |
| **Correctness** | Does what is there have the right name, type, value and form? | a value that is wrong |

A trace can carry every attribute and still be of no use. In [examples/complete-but-wrong.json](examples/complete-but-wrong.json) nothing is missing, but the exporter wrote numbers and lists as text. `"2140"` and `"210"` are no token counts that a cost report could add up:

```text
$ brillq-signal check examples/complete-but-wrong.json
1 span, 1 GenAI span, 4 errors, 0 warnings (conventions v0.1.0).
completeness 100/100: 0 of the 12 attributes that the conventions ask for are missing
correctness 75/100: 4 of the 16 recorded values are wrong
  gen_ai.client.inference: 1
ERROR   wrong-type: [chat gpt-x] gen_ai.request.max_tokens should be int, found string
ERROR   wrong-type: [chat gpt-x] gen_ai.response.finish_reasons should be string[], found string
ERROR   wrong-type: [chat gpt-x] gen_ai.usage.input_tokens should be int, found string
ERROR   wrong-type: [chat gpt-x] gen_ai.usage.output_tokens should be int, found string
```

The picture keeps the two apart as well: a ring and a column of squares for what is there, and another for what is right. Here the agent of the demo, recorded by such an exporter:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wrong-dark.svg">
    <img src="docs/wrong-light.svg" alt="The same agent, with an exporter that writes every value as text: nothing is missing, and 21 of 57 values are wrong." width="100%">
  </picture>
</p>

It happens in practice. Among the spans of [real instrumentations](validation/README.md) there are token counts written as decimals, and lists of finish reasons written as one text. In CI each score can have a limit of its own: `--min-completeness 80 --min-correctness 100`.

## 🎨 Every result is a picture

`--report FILE` saves the result as a page you can send to anyone: the animated picture first, then the details in tables. It is one file that works offline, runs no scripts, loads nothing and follows the light or dark setting of the reader. A name ending in `.svg` saves the picture alone, ready for a README or a pull request.

```bash
brillq-signal check traces.json --report traces.html
brillq-signal demo --report demo.html
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/more-dark.svg">
    <img src="docs/more-light.svg" alt="The same agent with complete and correct spans." width="100%">
  </picture>
</p>

<p align="center"><sub>The same agent with complete and correct spans. Every picture of a trace on this page is drawn by the tool from a real result.</sub></p>

## 🆚 Side by side

| | Looking at a trace viewer | OpenTelemetry's own checker | brillQ Signal |
|---|:---:|:---:|:---:|
| Shows single spans | ✅ | — | ✅ |
| Reports deprecated names, wrong types and values | — | ✅ | ✅ |
| Reports failed spans without an error type | — | ✅ | ✅ |
| Reports attributes that are missing | — | in part | ✅ |
| Scores what is missing and what is wrong | — | — | ✅ |
| Checks against a version of the conventions that you choose | — | ✅ | ✅ |
| Warns that message content is recorded | — | — | ✅ |
| Reads the file that the Collector exports | — | — | ✅ |
| Fails a build | — | ✅ | ✅, also below a score |
| Checks events and metrics | — | ✅ | — |

OpenTelemetry's checker is [weaver](https://github.com/open-telemetry/weaver) with the rules of the [conformance project](https://github.com/open-telemetry/semantic-conventions-conformance). It receives a stream of telemetry and suits those who write instrumentations. [Both tools read the same spans](#-measured-on-data-made-by-others) in our measurement.

## 📏 Measured on data made by others

<p align="center">
  <picture>
    <source media="(max-width: 700px) and (prefers-color-scheme: dark)" srcset="docs/measured-phone-dark.svg">
    <source media="(max-width: 700px)" srcset="docs/measured-phone-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="docs/measured-dark.svg">
    <img src="docs/measured-light.svg" alt="438 of 443 problems that OpenTelemetry&#x27;s own checker finds are found here as well. Missing data found (165 attributes that OpenTelemetry&#x27;s checker calls missing): brillQ Signal 99.4%. Wrong data found (278 names, types and values that it calls wrong): brillQ Signal 98.6%, a look at the attribute names alone 75.5%. Reported problems that hold (311 errors and warnings of brillQ Signal): by the checker or the documents 98.7%, by the checker alone 75.6%. Found by the next conventions (482 problems, v0.2.0-unreleased): brillQ Signal 98.3%. Not checked: events, metrics and attributes outside GenAI. OpenTelemetry&#x27;s checker judges them too." width="100%">
  </picture>
</p>

OpenTelemetry has a [checker of its own](https://github.com/open-telemetry/weaver) for telemetry, and [rules for GenAI spans](https://github.com/open-telemetry/semantic-conventions-conformance) to go with it. Both tools read the same 13,146 spans, recorded from the test suites of [OpenTelemetry's](https://github.com/open-telemetry/opentelemetry-python-genai) instrumentations, [OpenLLMetry](https://github.com/traceloop/openllmetry), [Logfire](https://github.com/pydantic/logfire) and [Pydantic AI](https://github.com/pydantic/pydantic-ai). One half of the packages served to find mistakes in the library; the figures are from the other half.

- **What the checker finds, brillQ Signal finds.** 164 of 165 missing attributes, and 274 of 278 pieces of wrong data, from old attribute names to messages that break their schema. Four of the other five are span names that are right by the text of the conventions.
- **What it reports holds.** The checker confirms 235 of its 311 errors and warnings, and the documents of the conventions 72 more, such as missing token counts of an agent. Four cannot be decided from the span, and none is wrong.
- **It keeps pace with the conventions.** By the version that is being prepared it finds 474 of 482 problems. [Every week](https://github.com/brillQ-today/brillq-signal/actions/workflows/conventions.yml) GitHub reads the last release and the coming version and measures again, and [a page](https://github.com/brillQ-today/brillq-signal/tree/conventions) shows what comes, with the file to check your own traces by it.
- **What it leaves to the checker** are events, metrics and attributes outside GenAI. brillQ Signal reads a file in a second or two, with nothing to download or to set up. More in [validation/README.md](validation/README.md).

brillQ ran the measurement; the data and the labels are the work of others. [GitHub repeats it](https://github.com/brillQ-today/brillq-signal/actions/workflows/validation.yml) after every change of the code, and so can you: `python validation/run.py --check`. If you try the library on data of your own, [tell us what came out](https://github.com/brillQ-today/brillq-signal/issues/new?template=2-measurement.yml), good or bad.

## 💡 In plain words

Agent systems are instrumented with OpenTelemetry so that a dashboard can show what each run cost, how long it took and where it failed. That only works when the traces follow the OpenTelemetry GenAI semantic conventions. In practice they mix old and new attribute names, miss token counts, record failures without an error type, name spans freely, and sometimes record whole conversations without anyone deciding to.

brillQ Signal checks exported traces against the conventions, span by span: required and recommended attributes, their types and values, deprecated names with their replacements, span names and kinds, errors, recorded message content and the structure of the trace. It ends with two scores from 0 to 100, one for what is missing and one for what is wrong, so the quality of instrumentation can be tracked and enforced in CI.

Use it before a cost report, a dashboard or an incident review depends on your traces.

## ✨ What it does

What it checks in every GenAI span:

- 📋 required and recommended attributes for each span type (inference, embeddings, retrieval, agent creation and invocation, tool execution, planning, memory, MCP, A2A), including provider-specific rules for OpenAI, Anthropic, AWS Bedrock and Azure;
- 🔤 attribute types and well-known values (`OpenAI` instead of `openai` is reported);
- 🧾 recorded messages, instructions, tool definitions, documents and memories, by their official JSON schemas;
- 🗓️ deprecated attributes, with their replacements;
- ❓ attribute names that are not in the conventions, with the likely intended name;
- 🏷️ span names (`chat gpt-x`, `execute_tool search`) and span kinds;
- ❌ failed spans without `error.type`, an `error.type` without the error status, and a status of OK, which the conventions leave unset;
- 🔒 recorded message content (`gen_ai.input.messages` and similar), as a privacy note;
- 🌳 trace structure: spans whose parent is missing, tool spans outside any agent, resources without `service.name`.

It ends with two scores from 0 to 100, and CI can hold each to a limit:

- **completeness** is the share of the attributes asked for that are there; required ones make up 60% of it, recommended ones 40%;
- **correctness** is the share of the recorded values that pass every check. The name, the kind and the status of a span count as values too.

The conventions are bundled as data generated from the official [semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai) repository, release v0.1.0 (127 attributes, 17 span types, 11 refinements). `tools/build_conventions.py` makes the same data of any other version, and `--conventions FILE` checks by it. For the coming version the file is [ready every week](https://github.com/brillQ-today/brillq-signal/tree/conventions).

## 📦 Install

```bash
pip install git+https://github.com/brillQ-today/brillq-signal
```

Python 3.10 or newer, no dependencies.

Run `brillq-signal` without arguments for an overview and `brillq-signal --help` for every option. Output is coloured on a terminal (set `NO_COLOR=1` to switch that off). Wrong input gets a one-line message and exit code 2, not a traceback.

## 📖 Usage

Export traces as OTLP JSON (for example with the OpenTelemetry Collector `file` exporter), then:

```bash
brillq-signal check traces.json
brillq-signal check traces.json --markdown
brillq-signal check traces/*.json --strict --min-completeness 80 --min-correctness 100   # for CI
brillq-signal check traces.json --conventions coming.json                                # by another version of the conventions
brillq-signal conventions                                                                # span types and name templates
```

Example output:

```text
$ brillq-signal check examples/usual-mistakes.json
4 spans, 4 GenAI spans, 4 errors, 4 warnings (conventions v0.1.0).
completeness 88.2/100: 3 of the 29 attributes that the conventions ask for are missing
correctness 90/100: 5 of the 50 recorded values are wrong
  gen_ai.client.inference: 2
  gen_ai.execute_tool: 1
  gen_ai.invoke_agent.internal: 1
WARNING deprecated-attribute: [openai.chat] gen_ai.system is deprecated; use gen_ai.provider.name
ERROR   wrong-type: [openai.chat] gen_ai.request.max_tokens should be int, found string
WARNING unknown-attribute: [openai.chat] gen_ai.usage.input_token is not in the conventions; did you mean gen_ai.usage.input_tokens?
ERROR   wrong-content: [openai.chat] gen_ai.input.messages does not follow its JSON schema: [0].parts is missing
ERROR   missing-required: [openai.chat] gen_ai.provider.name is required on gen_ai.client.inference spans
WARNING missing-recommended: [openai.chat] gen_ai.usage.input_tokens is recommended on gen_ai.client.inference spans
WARNING span-name: [openai.chat] span name should be 'chat gpt-x'
ERROR   missing-error-type: [execute_tool lookup_order] the span failed (status ERROR) but has no error.type
```

Exit code 1 when there are errors (with `--strict` also warnings), or when a score is below its limit, `--min-completeness` or `--min-correctness`.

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

- Correct means that a value has the name, the type and the form that the conventions ask for, not that it is true. A wrong token count passes when it is a whole number.
- Conditional requirements are checked where the span tells whether the condition holds (`server.address` is set, the request was streamed). The others are not reported, except a missing `gen_ai.request.model`, because without it no cost can be computed.
- Settings that only the caller can choose, such as the temperature, are not asked for. A request without them is complete.
- A span that carries nothing but the name of its agent or conversation counts as one of the application and is not judged.
- Only spans are checked, not events and metrics.
- The conventions are still in development. The bundled data follows release v0.1.0, and [a page](https://github.com/brillQ-today/brillq-signal/tree/conventions) shows what the coming version asks differently.

## 🧰 The brillQ family

Ten small tools for people who build with AI agents. Each works on its own, has no dependencies and shows its result as a picture.

| | |
|---|---|
| [brillQ Playbook](https://github.com/brillQ-today/brillq-playbook) | ten skills that teach coding agents to build agent systems |
| [brillQ Probe](https://github.com/brillQ-today/brillq-probe) | an MCP server seen the way an agent sees it |
| [brillQ Schema](https://github.com/brillQ-today/brillq-schema) | one JSON Schema for every model provider |
| [brillQ Digest](https://github.com/brillQ-today/brillq-digest) | tables and time series in a few hundred tokens |
| [brillQ Patch](https://github.com/brillQ-today/brillq-patch) | applies the patches models actually write |
| [brillQ Flow](https://github.com/brillQ-today/brillq-flow) | holds back tool calls that prompt injection may have caused |
| [brillQ Ledger](https://github.com/brillQ-today/brillq-ledger) | approvals, exactly-once actions and budgets |
| [brillQ Fuse](https://github.com/brillQ-today/brillq-fuse) | a circuit breaker for runs that loop or overspend |
| **brillQ Signal** | checks agent traces against the OpenTelemetry conventions |
| [brillQ Culprit](https://github.com/brillQ-today/brillq-culprit) | finds the step that broke a failed run |

## 🤝 Quality, security and contributions

| | |
|---|---|
| **Tests** | [run on GitHub](https://github.com/brillQ-today/brillq-signal/actions/workflows/ci.yml) after every change and every week: Linux with Python 3.10 to 3.15, Windows and macOS with Python 3.13, together with checks of types and style |
| **The family** | [one agent that uses all ten](https://github.com/brillQ-today/brillQ-today/tree/main/integration): after every push this library [runs together with the nine others](https://github.com/brillQ-today/brillq-signal/actions/workflows/family.yml) |
| **Coverage** | [a public page](https://github.com/brillQ-today/brillq-signal/tree/coverage) shows for every file which lines and branches the tests run |
| **Validation** | [validation/](validation/README.md): the library measured on data and labels made by others, with what it misses; [repeated on GitHub](https://github.com/brillQ-today/brillq-signal/actions/workflows/validation.yml) after every change of the code |
| **Conventions** | [a page](https://github.com/brillQ-today/brillq-signal/tree/conventions) that GitHub [writes every week](https://github.com/brillQ-today/brillq-signal/actions/workflows/conventions.yml): the last release and the coming version, read and measured again |
| **Security** | [SECURITY.md](SECURITY.md): what the library touches, its known limits, and how to report a vulnerability |
| **Contributions** | [CONTRIBUTING.md](CONTRIBUTING.md): where to start, how to set up, and what we look for |
| **Citation** | [CITATION.cff](CITATION.cff), also behind "Cite this repository" on GitHub |

## 📄 Licence

Apache License 2.0. Copyright 2026 brillQ sp. z o.o. The fonts in the reports (Poppins, Caveat, JetBrains Mono) are under the SIL Open Font License 1.1. The bundled conventions data is derived from the OpenTelemetry semantic conventions, Apache License 2.0, copyright The OpenTelemetry Authors.

Contact: hello@brillq.today

## 🔗 Links

- [brillq.today](https://brillq.today)
- [OpenTelemetry GenAI semantic conventions](https://github.com/open-telemetry/semantic-conventions-genai)
