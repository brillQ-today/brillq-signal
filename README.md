<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/result-dark.svg">
    <img src="docs/result-light.svg" alt="A trace of a support agent: on each span the attributes that are missing and the values that are wrong, a score for each, and the repair to begin with" width="100%">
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
  <a href="#-with-your-framework">Your framework</a> ·
  <a href="#-every-result-is-a-picture">Pictures and reports</a> ·
  <a href="#-side-by-side">Side by side</a> ·
  <a href="#-measured-on-data-made-by-others">Measured</a> ·
  <a href="#-usage">Usage</a> ·
  <a href="#-the-brillq-family">The brillQ family</a>
</p>

<table>
  <tr>
    <td width="50%" valign="top"><b>📋 Checks every GenAI span</b><br>Attributes, types, values, names, kinds, errors and message content, by the version of the official conventions that the span follows.</td>
    <td width="50%" valign="top"><b>🔧 Says what to write instead</b><br>Each finding has its repair: the right name for an old or misspelt one, the value in the right form, the source of a missing one.</td>
  </tr>
  <tr>
    <td width="50%" valign="top"><b>🧩 Works with your framework</b><br>Pydantic AI, LangChain, OpenAI Agents SDK and everything else that speaks OpenTelemetry, checked while your program runs.</td>
    <td width="50%" valign="top"><b>🔢 Refuses impossible numbers</b><br>17.7 tokens, <code>true</code> as a count or more cached tokens than tokens are errors, and nothing is rounded.</td>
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

A trace can carry every attribute and still be of no use. In [examples/complete-but-wrong.json](examples/complete-but-wrong.json) nothing is missing, but the exporter wrote numbers and lists as text. `"2140"` and `"210"` are no token counts that a cost report could add up. Below each finding stands what to write instead:

```text
$ brillq-signal check examples/complete-but-wrong.json
1 span, 1 GenAI span, 4 errors, 0 warnings (conventions v0.1.0).
completeness 100/100: 0 of the 12 attributes that the conventions ask for are missing
correctness 75/100: 4 of the 16 recorded values are wrong
  gen_ai.client.inference: 1
ERROR   wrong-type: [chat gpt-x] gen_ai.request.max_tokens should be int, found string
    fix: record the whole number 1024, in OTLP JSON "intValue": "1024"
ERROR   wrong-type: [chat gpt-x] gen_ai.response.finish_reasons should be string[], found string
    fix: record a list of texts, in OTLP JSON like "arrayValue": {"values": [{"stringValue": "stop"}]}
ERROR   wrong-type: [chat gpt-x] gen_ai.usage.input_tokens should be int, found string
    fix: record the whole number 2140, in OTLP JSON "intValue": "2140"
ERROR   wrong-type: [chat gpt-x] gen_ai.usage.output_tokens should be int, found string
    fix: record the whole number 210, in OTLP JSON "intValue": "210"
```

The picture keeps the two apart as well: a ring and a column of squares for what is there, and another for what is right. Here the agent of the demo, recorded by such an exporter:

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/wrong-dark.svg">
    <img src="docs/wrong-light.svg" alt="The same agent, with an exporter that writes every value as text: nothing is missing, and 21 of 57 values are wrong." width="100%">
  </picture>
</p>

It happens in practice. Among the spans of [real instrumentations](validation/README.md) there are token counts written as decimals, lists of finish reasons written as one text, and a total of 4 input tokens of which 18,131 came from the cache. In CI each score can have a limit of its own: `--min-completeness 80 --min-correctness 100`.

## 🧩 With your framework

Whatever records its spans with the OpenTelemetry SDK for Python can be checked while it runs. In a test:

```python
from brillq_signal.otel import Checker

provider.add_span_processor(checker := Checker())  # the tracer provider of your program
run_the_agent()
assert checker.report().errors == []
```

In production the SDK runs the checker in the background, here for 5% of the traces. Each kind of finding gets one line in the log, never with what people and models said, and an error in the checker does not reach your program. With `on_finding=` a function of yours gets every finding.

```python
import logging
from opentelemetry.sdk.trace.export import BatchSpanProcessor

checker = Checker(log=logging.getLogger("telemetry"), sample=0.05)
provider.add_span_processor(BatchSpanProcessor(checker))
```

The same agent, with one tool and one question, in eight programs, and what their spans lack or get wrong. `gen_ai.` is left out of the names:

| Program | Complete | Correct | What is the matter |
|---|---:|---:|---|
| [Pydantic AI](examples/frameworks/pydantic_ai_agent.py) 2.85 | 88.2 | 95.8 | missing: `response.finish_reasons`, `usage.input_tokens`, `usage.output_tokens`, `openai.api.type`<br>wrong: `input.messages`, `system` |
| [LangChain](examples/frameworks/langchain_agent.py) 1.7 | 83.5 | 100 | missing: `response.finish_reasons`, `usage.input_tokens`, `usage.output_tokens`, `openai.api.type`, `server.address` |
| [LangSmith](examples/frameworks/langsmith_agent.py) 0.18 | 58 | 36.3 | missing: `provider.name`, `response.finish_reasons`, `response.id`, `response.model`, `openai.api.type`, `server.address`<br>wrong: `completion`, `prompt`, `system`, `tool.definitions`, kind of the span, name of the span, status of the span |
| [OpenAI Agents SDK](examples/frameworks/openai_agents_agent.py) 0.30 | 97.6 | 100 | missing: `response.finish_reasons` |
| [LlamaIndex](examples/frameworks/llama_index_agent.py) 0.14 | 89.4 | 100 | missing: `response.finish_reasons`, `usage.input_tokens`, `usage.output_tokens`, `openai.api.type` |
| [Microsoft Agent Framework](examples/frameworks/agent_framework_agent.py) 1.29 | 85.2 | 82.7 | missing: `openai.api.type`, `server.port`<br>wrong: `response.finish_reasons`, `usage.cache_creation.input_tokens`, kind of the span, `server.address` |
| [Google ADK](examples/frameworks/google_adk_agent.py) 2.17 | 81.3 | 94.2 | missing: `response.finish_reasons`, `response.id`, `usage.input_tokens`, `usage.output_tokens`, `server.address`<br>wrong: `workflow.name`, kind of the span |
| [Strands](examples/frameworks/strands_agent.py) 1.72 | 69.3 | 66.6 | missing: `provider.name`, `response.finish_reasons`, `response.id`, `response.model`, `server.address`<br>wrong: `system`, `usage.cache_creation.input_tokens`, `usage.cache_read_input_tokens`, `usage.cache_write_input_tokens`, `usage.completion_tokens`, `usage.prompt_tokens`, name of the span, status of the span |

The spans of LangChain, of the OpenAI Agents SDK and of LlamaIndex come from OpenTelemetry's packages for them, and the others record their own. In four programs the span of the agent has no token counts, so the cost of a run has to be added up from the calls of the model. [GitHub runs each program](https://github.com/brillQ-today/brillq-signal/actions/workflows/ci.yml) with the real framework and a stand-in for the provider, and compares this table.

<details>
<summary>The program for Pydantic AI, and what it prints</summary>

```python
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from pydantic_ai import Agent

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
Agent.instrument_all()

agent = Agent("openai:gpt-6.1-sol", name="support")


@agent.tool_plain
def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent.run_sync("Where is order 17?")
print(checker.report())
```

```text
4 spans, 4 GenAI spans, 1 error, 7 warnings (conventions v0.1.0).
completeness 88.2/100: 5 of the 29 attributes that the conventions ask for are missing
correctness 95.8/100: 3 of the 72 recorded values are wrong
  gen_ai.client.inference: 2
  gen_ai.execute_tool: 1
  gen_ai.invoke_agent.internal: 1
WARNING deprecated-attribute: [chat gpt-6.1-sol] gen_ai.system is deprecated
    fix: leave it out, gen_ai.provider.name is there
WARNING missing-recommended: [chat gpt-6.1-sol] openai.api.type is recommended on gen_ai.client.inference spans
    fix: record "chat_completions" or "responses", depending on the address that was called
WARNING deprecated-attribute: [chat gpt-6.1-sol] gen_ai.system is deprecated
    fix: leave it out, gen_ai.provider.name is there
ERROR   wrong-content: [chat gpt-6.1-sol] gen_ai.input.messages does not follow its JSON schema: [2].parts[0].response is missing
    fix: add "response" to [2].parts[0]
WARNING missing-recommended: [chat gpt-6.1-sol] openai.api.type is recommended on gen_ai.client.inference spans
    fix: record "chat_completions" or "responses", depending on the address that was called
WARNING missing-recommended: [invoke_agent support] gen_ai.response.finish_reasons is recommended on gen_ai.invoke_agent.internal spans
    fix: record the reasons in the response as a list with one for each choice, such as ["stop"]
WARNING missing-recommended: [invoke_agent support] gen_ai.usage.input_tokens is recommended on gen_ai.invoke_agent.internal spans
    fix: record all input tokens that the response counts, including those from a cache
WARNING missing-recommended: [invoke_agent support] gen_ai.usage.output_tokens is recommended on gen_ai.invoke_agent.internal spans
    fix: record all output tokens that the response counts, including those for reasoning
```

</details>

## 🎨 Every result is a picture

`--report FILE` saves the result as a page you can send to anyone: the animated picture with the repair to begin with, then every finding in tables. It is one file that works offline, runs no scripts, loads nothing and follows the light or dark setting of the reader. A name ending in `.svg` saves the picture alone, ready for a README or a pull request.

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
| Says what to write instead | — | in part | ✅ |
| Reports numbers that contradict each other | — | — | ✅ |
| Reports failed spans without an error type | — | ✅ | ✅ |
| Reports attributes that are missing | — | in part | ✅ |
| Scores what is missing and what is wrong | — | — | ✅ |
| Checks against a version of the conventions that you choose | — | ✅ | ✅, or the one that each span names |
| Warns that message content is recorded | — | — | ✅ |
| Reads the file that the Collector exports | — | — | ✅ |
| Runs inside your Python program | — | as a program beside it | ✅ |
| Fails a build | — | ✅ | ✅, also below a score |
| Checks events and metrics | — | ✅ | — |

OpenTelemetry's checker is [weaver](https://github.com/open-telemetry/weaver) with the rules of the [conformance project](https://github.com/open-telemetry/semantic-conventions-conformance). It receives a stream of telemetry and suits those who write instrumentations. [Both tools read the same spans](#-measured-on-data-made-by-others) in our measurement.

## 📏 Measured on data made by others

<p align="center">
  <picture>
    <source media="(max-width: 700px) and (prefers-color-scheme: dark)" srcset="docs/measured-phone-dark.svg">
    <source media="(max-width: 700px)" srcset="docs/measured-phone-light.svg">
    <source media="(prefers-color-scheme: dark)" srcset="docs/measured-dark.svg">
    <img src="docs/measured-light.svg" alt="431 of 443 problems that OpenTelemetry&#x27;s own checker finds are found here as well. Missing data found (165 attributes that OpenTelemetry&#x27;s checker calls missing): brillQ Signal 95.2%. Wrong data found (278 names, types and values that it calls wrong): brillQ Signal 98.6%, a look at the attribute names alone 75.5%. Reported problems that hold (308 errors and warnings of brillQ Signal): by the checker or the documents 98.1%, by the checker alone 73.7%. Found by the next conventions (482 problems, v0.2.0-unreleased): brillQ Signal 96.9%. OTLP JSON taken and refused rightly (164 values from protobuf&#x27;s tests for its parsers): brillQ Signal 100.0%, the official parser for Python 86.6%. Not checked: events, metrics and attributes outside GenAI. OpenTelemetry&#x27;s checker judges them too." width="100%">
  </picture>
</p>

OpenTelemetry has a [checker of its own](https://github.com/open-telemetry/weaver) for telemetry, and [rules for GenAI spans](https://github.com/open-telemetry/semantic-conventions-conformance) to go with it. Both tools read the same 13,146 spans, recorded from the test suites of [OpenTelemetry's](https://github.com/open-telemetry/opentelemetry-python-genai) instrumentations, [OpenLLMetry](https://github.com/traceloop/openllmetry), [Logfire](https://github.com/pydantic/logfire) and [Pydantic AI](https://github.com/pydantic/pydantic-ai). One half of the packages served to find mistakes in the library; the figures are from the other half.

- **What the checker finds, brillQ Signal finds.** 157 of 165 missing attributes, and 274 of 278 pieces of wrong data, from old attribute names to messages that break their schema. The documents of the conventions bear out [none of the other twelve](validation/README.md#what-it-misses): most of them are attributes that hold what a request names "if specified".
- **What it reports holds.** The checker confirms 227 of its 308 errors and warnings, and the documents 75 more. Six cannot be decided, and none is wrong.
- **Kinds count, not only cases.** One rule can find the same thing in ten packages. Counted once, the 443 problems are 110 kinds, and 106 of them are found wherever the checker reports them. The 75 that only the documents bear out are 13 kinds, and the checker reports 4 of these in other places.
- **It keeps pace with the conventions.** By the version that is being prepared it finds 467 of 482 problems. [Every week](https://github.com/brillQ-today/brillq-signal/actions/workflows/conventions.yml) GitHub reads the last release and the coming version and measures again, and [a page](https://github.com/brillQ-today/brillq-signal/tree/conventions) shows what comes, with the file to check your own traces by it.
- **It reads OTLP JSON to the letter.** Of 164 values from the tests that protobuf has for its own parsers it takes and refuses all as the tests ask, and the official parser for Python 142. The reader was written with these tests at hand.
- **What it leaves to the checker** are events, metrics and attributes outside GenAI. brillQ Signal reads thousands of spans in a few seconds, with nothing to download or to set up. More in [validation/README.md](validation/README.md).

brillQ ran the measurement; the data and the labels are the work of others. [GitHub repeats it](https://github.com/brillQ-today/brillq-signal/actions/workflows/validation.yml) after every change of the code, and so can you: `python validation/run.py --check`. If you try the library on data of your own, [tell us what came out](https://github.com/brillQ-today/brillq-signal/issues/new?template=2-measurement.yml), good or bad.

## 💡 In plain words

Agent systems are instrumented with OpenTelemetry so that a dashboard can show what each run cost, how long it took and where it failed. That only works when the traces follow the OpenTelemetry GenAI semantic conventions. In practice they mix old and new attribute names, miss token counts, record failures without an error type, name spans freely, and sometimes record whole conversations without anyone deciding to.

brillQ Signal checks traces against the conventions, span by span, from a file or while the program runs. It says what is missing, what is wrong and what to write instead. Two scores from 0 to 100 show how far the instrumentation has come, and CI can hold them.

Use it before a cost report, a dashboard or an incident review depends on your traces.

## ✨ What it does

What it checks in every GenAI span:

- 📋 required and recommended attributes for each span type (inference, embeddings, retrieval, agent creation and invocation, tool execution, planning, memory, MCP, A2A), including provider-specific rules for OpenAI, Anthropic, AWS Bedrock and Azure;
- 🔤 attribute types and well-known values (`OpenAI` instead of `openai` is reported);
- 🧱 the form of OTLP JSON: ids, times, the numbers of enums and one value of the right kind for each attribute. What the format allows is accepted, also `17` without quotes, `17.0` and `1e3`. What it forbids, such as `17.7` or `true` as an `intValue`, is an error and never converted in silence;
- 🔢 numbers that cannot be true (a negative count, port 70000, a top-p of 2) and numbers that contradict each other (more cached input tokens than input tokens, a first chunk after the end of the span);
- 🧾 recorded messages, instructions, tool definitions, documents and memories, by their official JSON schemas;
- 🗓️ deprecated and misspelt attributes, with the name that takes their place;
- 🏷️ span names (`chat gpt-x`, `execute_tool search`) and span kinds;
- ❌ failed spans without `error.type`, an `error.type` without the error status, and a status of OK, which the conventions leave unset;
- 🔒 recorded message content (`gen_ai.input.messages` and similar), as a privacy note;
- 🌳 trace structure: ids that are used twice, circles, spans whose parent is missing, tool spans outside any agent, resources without `service.name`.

**Every finding has a repair**, in the text, in Markdown, in JSON (`fix`), in the report and in Python (`Finding.fix`). It repeats a value only when that is a number or a word that the conventions list, never what somebody said. Your files stay as they are.

**Two scores** from 0 to 100, and CI can hold each to a limit:

- **completeness** is the share of the attributes asked for that are there; required ones make up 60% of it, recommended ones 40%;
- **correctness** is the share of the recorded values that pass every check. The name, the kind and the status of a span count as values too. Both scores are rounded down, so 100 means that nothing is missing or wrong.

**Sixteen versions of the conventions** come with the package as data: the release v0.1.0 of [semantic-conventions-genai](https://github.com/open-telemetry/semantic-conventions-genai) (129 attributes, 17 span types, 11 refinements) and all releases of the general conventions that describe GenAI spans, v1.28.0 to v1.41.1. A span is checked by the version that the `schemaUrl` of its scope names, and by v0.1.0 when that is none of them.

## 📦 Install

```bash
pip install git+https://github.com/brillQ-today/brillq-signal
```

Python 3.10 or newer, no dependencies. `Checker` needs the OpenTelemetry SDK, 1.25 or newer. A program that records spans has it already, and the extra `otel` of this package brings it along.

Run `brillq-signal` without arguments for an overview and `brillq-signal --help` for every option. Output is coloured on a terminal (set `NO_COLOR=1` to switch that off). Wrong input gets a one-line message and exit code 2, not a traceback.

## 📖 Usage

Export traces as OTLP JSON (for example with the OpenTelemetry Collector `file` exporter), then:

```bash
brillq-signal check traces.json
brillq-signal check traces.json --markdown       # or --json
brillq-signal check traces.json --show-info      # also the notes, such as recorded messages
brillq-signal check traces/*.json --strict --min-completeness 80 --min-correctness 100
brillq-signal conventions                        # span types, name templates and versions
```

In CI the exit code is 1 when there are errors (with `--strict` also warnings), or when a score is below its limit.

<details>
<summary>Example output: the usual mistakes, each with its repair</summary>

```text
$ brillq-signal check examples/usual-mistakes.json
4 spans, 4 GenAI spans, 4 errors, 4 warnings (conventions v0.1.0).
completeness 88.4/100: 3 of the 30 attributes that the conventions ask for are missing
correctness 90/100: 5 of the 50 recorded values are wrong
  gen_ai.client.inference: 2
  gen_ai.execute_tool: 1
  gen_ai.invoke_agent.internal: 1
WARNING deprecated-attribute: [openai.chat] gen_ai.system is deprecated
    fix: record gen_ai.provider.name = "openai" in its place
ERROR   wrong-type: [openai.chat] gen_ai.request.max_tokens should be int, found string
    fix: record the whole number 1024, in OTLP JSON "intValue": "1024"
WARNING unknown-attribute: [openai.chat] gen_ai.usage.input_token is not in the conventions
    fix: record gen_ai.usage.input_tokens = 2140 in its place
ERROR   wrong-content: [openai.chat] gen_ai.input.messages does not follow its JSON schema: [0].parts is missing
    fix: add "parts" to [0]
ERROR   missing-required: [openai.chat] gen_ai.provider.name is required on gen_ai.client.inference spans
    fix: gen_ai.system holds it: record gen_ai.provider.name = "openai" in its place
WARNING missing-recommended: [openai.chat] gen_ai.usage.input_tokens is recommended on gen_ai.client.inference spans
    fix: gen_ai.usage.input_token holds it: record gen_ai.usage.input_tokens = 2140 in its place
WARNING span-name: [openai.chat] span name should be 'chat gpt-x'
    fix: name it "chat gpt-x", after gen_ai.operation.name and gen_ai.request.model
ERROR   missing-error-type: [execute_tool lookup_order] the span failed (status ERROR) but has no error.type
    fix: record the class of the exception or the code of the error, such as "TimeoutError" or "429", and "_OTHER" when nobody knows
```

</details>

### By another version of the conventions

`--conventions` names the version to check by. Give it again, and it says what else has to change before the spans are right by that one too:

```text
$ brillq-signal check examples/older-version.json --conventions 1.36 --conventions 1.40
1 span, 1 GenAI span, 0 errors, 0 warnings (conventions v1.36.0).
completeness 100/100: 0 of the 11 attributes that the conventions ask for are missing
correctness 100/100: 0 of the 14 recorded values are wrong
  gen_ai.inference.client: 1

By v1.40.0: completeness 82.2/100, correctness 92.8/100, 2 things to change:
- gen_ai.system is deprecated (1 span): record gen_ai.provider.name = "openai" in its place
- openai.api.type is recommended on gen_ai.inference.client spans (1 span): record "chat_completions" or "responses", depending on the address that was called
```

It takes a file as well: for the coming version one is [ready every week](https://github.com/brillQ-today/brillq-signal/tree/conventions), and `tools/build_conventions.py` makes them of any other.

### In Python

```python
from brillq_signal import conventions, lint, load_spans

spans = load_spans("traces.json")
report = lint(spans)
print(report.completeness, report.correctness)
for finding in report.errors:
    print(finding.span, finding.attribute, finding.message, finding.fix)

other = lint(spans, conventions("1.40"))
print(other.beyond(report))  # what v1.40 asks on top
```

`spans_from_otlp` takes an export request that is in memory already. `make_span` and `lint_span` are for tests of your own instrumentation without an SDK. Besides the findings, `lint_span` returns a `Tally`: the type of the span, what was asked of it and which values hold.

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

- Correct means that a value has the name, the type and the form that the conventions ask for, and does not contradict the rest of its span. It does not mean that it is true. A wrong token count passes when it is a possible one.
- Conditional requirements are checked where the span tells whether the condition holds (`server.address` is set, the request was streamed). The others are not reported, except a missing `gen_ai.request.model`, because without it no cost can be computed.
- What only the caller can choose, such as the temperature or the formats of embeddings, is not asked for. A request without them is complete.
- A span that carries nothing but the name of its agent or conversation counts as one of the application and is not judged.
- The conventions allow operations of your own. Such a span gets a note, and nothing is asked of it.
- Only spans are checked, not events and metrics. OTLP is read as JSON, not in the binary form of protobuf.
- `Checker` is for Python. Programs in other languages can send their spans through the Collector to a file.
- The conventions are still in development. The latest data follow release v0.1.0, and [a page](https://github.com/brillQ-today/brillq-signal/tree/conventions) shows what the coming version asks differently.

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
| **Tests** | [run on GitHub](https://github.com/brillQ-today/brillq-signal/actions/workflows/ci.yml) after every change and every week: Linux with Python 3.10 to 3.15, Windows and macOS with Python 3.13, the eight programs with frameworks on Linux, together with checks of types and style |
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
