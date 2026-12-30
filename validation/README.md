# Measured on other people's data

The spans, the checker and the conventions come from the projects named below. brillQ ran the measurement. `run.py` repeats it.

## What was asked

1. How many of the problems that OpenTelemetry's own checker finds does `brillq-signal check` find too?
2. How many of the problems that brillQ Signal reports hold?

## Whose data and tools

| Source | What it is | Version | Licence |
|---|---|---|---|
| [OpenTelemetry's instrumentations for GenAI](https://github.com/open-telemetry/opentelemetry-python-genai) | spans of 16 packages | commit `45f250e` | Apache 2.0 |
| [OpenLLMetry](https://github.com/traceloop/openllmetry) | spans of 24 packages | commit `a998208` | Apache 2.0 |
| [Logfire](https://github.com/pydantic/logfire) | spans of 11 integrations | commit `7ae06b6` | MIT |
| [Pydantic AI](https://github.com/pydantic/pydantic-ai) | spans of the framework itself | commit `c7a768c` | MIT |
| [weaver](https://github.com/open-telemetry/weaver) | OpenTelemetry's checker, `weaver registry live-check` | v0.28.0 | Apache 2.0 |
| [Conformance project of OpenTelemetry](https://github.com/open-telemetry/semantic-conventions-conformance) | the rules for GenAI spans that the checker runs | commit `00c0e86` | Apache 2.0 |
| [Semantic conventions for GenAI](https://github.com/open-telemetry/semantic-conventions-genai) | the registry and the documents that both tools follow | v0.1.0 | Apache 2.0 |

`spans.jsonl.xz` holds texts from the test suites of the first four projects, under the licences of these projects. Copyright The OpenTelemetry Authors, Traceloop and Pydantic Services Inc.

## How it was measured

- **Spans.** The test suites of these projects run their instrumentations against recorded answers of real providers and against stand-ins. A pytest plugin, `record_spans.py`, wrote down every span as the instrumentation hands it over: 13,146 spans, 8,537 of them different, in `spans.jsonl.xz`. What the suites expect of the spans was not used.
- **Two halves.** Within each project a hash of the package name splits the packages. One half served to find mistakes in the library. Every figure below is from the other half, 25 packages with 6,937 spans, on which the finished library was measured.
- **Checker.** It runs as the conformance project sets it up, in the versions that the release v0.1.0 of the conventions names.
- **One problem** is a combination of package, operation, kind and attribute, such as "OpenAI, chat, missing attribute, `server.address`". A suite repeats the same span many times, but whoever maintains the instrumentation has one thing to correct. brillQ Signal has found a problem when it reports it on every span on which the checker does.
- **A reported problem holds** when the checker reports it too, or when the documents of the conventions ask for it. `documents.py` reads the requirement level and the condition from their tables. "If available" cannot be read from a span, so such a problem stays open. Among the spans with the same problem the worst verdict counts.
- Question 1 counts findings of every level, question 2 errors and warnings. Attributes outside GenAI are left out.
- Ranges in brackets are 95% Wilson intervals.

## Results

- brillQ Signal finds **438 of the 443 problems** that the checker reports, 98.9% (97.4-99.5). In 21 of the 25 packages it finds all of them.
- Of its own 313 errors and warnings **309 hold**, 98.7% (96.8-99.5). Four stay open, and none contradicts the documents.

| Kind of problem | Reported by the checker, and found | Reported by brillQ Signal | The checker agrees | Only the documents ask for it | Open |
|---|---:|---:|---:|---:|---:|
| unknown or deprecated name of an attribute | 210 of 210 | 39 | 39 | 0 | 0 |
| missing attribute | 161 of 161 | 232 | 161 | 67 | 4 |
| value outside the list | 36 of 36 | 6 | 6 | 0 | 0 |
| name of the span | 17 of 21 | 17 | 17 | 0 | 0 |
| content that breaks its JSON schema | 6 of 6 | 6 | 6 | 0 | 0 |
| type of the value | 5 of 5 | 5 | 5 | 0 | 0 |
| `error.type` without an error status, or the reverse | 3 of 4 | 3 | 3 | 0 | 0 |
| kind of the span | 0 of 0 | 5 | 0 | 5 | 0 |
| **all** | **438 of 443** | **313** | **237** | **72** | **4** |

- **Notes are not errors.** An instrumentation may add names and values of its own. brillQ Signal lists them as notes, and warns only when a name is deprecated or looks like a spelling mistake. That is why it finds 210 names and warns about 39.
- **Beyond the checker.** The 72 are mostly attributes that the documents recommend for agent spans (27), for OpenAI (16), for every GenAI span (`gen_ai.operation.name`, 10) or once `server.address` is set (9). The rules of the checker leave conditions and the pages of single providers out.
- **For comparison:** whoever compares only the names of attributes with the list finds 210 of the 443 problems, 47.4% (42.8-52.1).
- **Recorded twice.** `record.py` recorded the spans again in fresh environments, and the table came out the same.
- **Time.** brillQ Signal reads the 8,537 different spans in one to two seconds. The checker takes one to two minutes.

## What it misses

- **One failed span without `error.type`.** It carries nothing but the name of the agent it belongs to. brillQ Signal takes such a span for one of the application and does not judge it.
- **Four names of spans**, which are right by the documents. For `invoke_workflow` they ask for the operation and `gen_ai.agent.name`; the checker wants `gen_ai.workflow.name`, which the conventions do not have. For an agent with an empty name it wants a space after `invoke_agent`.
- **Events, metrics and attributes outside GenAI.** The checker judges them, brillQ Signal does not.

## Limits of the measurement

- **One registry for both.** The data that brillQ Signal carries is generated from the registry that the checker reads. The figures say that the rules are applied rightly, not that the registry is right.
- **Spans of tests.** Many come from the test of a single function and lack what the same instrumentation records in an application. The figures judge the two tools, not the instrumentations.
- **Kind of the span.** The rule of the checker never reports anything in this version, because its condition compares the operation with the wrong values. The documents decided these five problems alone.
- **What was known beforehand.** The findings of the checker for one package of this half, OpenLLMetry for OpenAI, were seen while it was set up. How the documents are read was written down when the problems were known; `run.py --sample 15` shows random ones with the verdict.
- **Two departures from the plan.** Logfire announces a span with a copy when it starts; these copies are left out. Unknown and deprecated names count as one kind, because the checker reports some deprecated names as unknown.

## Repeat it

```bash
pip install -e . -r validation/requirements.txt    # Python 3.13, on Linux or macOS
python validation/run.py                # measures and writes results.json
python validation/run.py --check        # exit code 1 when a figure differs from results.json
python validation/run.py --sample 15    # also shows random problems that only brillQ Signal reports
python validation/record.py FILE        # records the spans again; needs git, uv and 12 GB
```

The first run downloads a few dozen megabytes. A run takes two to three minutes.
