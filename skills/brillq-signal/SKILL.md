---
name: brillq-signal
description: Check and fix the OpenTelemetry GenAI instrumentation of an AI agent or LLM application with the brillq-signal command. Use when adding or reviewing tracing for model calls, agents, tools or MCP, when token or cost data is missing from traces, or when asked whether telemetry follows the GenAI semantic conventions.
license: Apache-2.0
compatibility: Requires Python 3.10+ and the brillq-signal package (pip install git+https://github.com/brillQ-today/brillq-signal).
---

# Checking GenAI telemetry

## Steps

1. Get an OTLP JSON export of a representative run (OpenTelemetry Collector `file` exporter, or the JSON export of the tracing tool in use). A Python program can also be checked without a file, see below.
2. Run `brillq-signal check traces.json --markdown`. It gives two scores: completeness, for attributes that are missing, and correctness, for values that are there and wrong. Judge and report them apart: 100 for completeness says nothing about wrong types or names.
3. Each finding has its repair: the last column in Markdown, the line `fix:` in the text, the field `fix` in JSON. Follow it in the code that records the span, never in the exported file. Begin with the errors:
   - missing required attributes (`gen_ai.operation.name`, `gen_ai.provider.name`), wrong attribute types, failed spans without `error.type`, and message content that breaks its JSON schema (`wrong-content` names the place, such as `[0].parts is missing`);
   - `wrong-format`, `out-of-range` and `contradiction`: a value that OTLP does not allow, a number that cannot be true, or two values that exclude each other. Find out where the number comes from; do not replace it with one that merely passes;
   - the status: `ERROR` together with `error.type` when the operation failed, otherwise unset, never `OK`;
   - then the warnings: deprecated and misspelt names, names and kinds of spans, and missing recommended attributes, above all token usage (`gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`).
   - spans that a framework or an instrumentation package records: look for a setting or a later version of it, or report the finding to its maintainers. Do not edit installed packages.
4. Treat `content-captured` notes (in the text only with `--show-info`) as a question for a person: recording prompts and answers may expose personal data.
5. Add `brillq-signal check ... --min-completeness <current score> --min-correctness <current score>` to CI so that neither score goes down.

## In a Python program

Whatever records its spans with the OpenTelemetry SDK can be checked in a test, also Pydantic AI, LangChain, the OpenAI Agents SDK and other frameworks:

```python
from brillq_signal.otel import Checker

provider.add_span_processor(checker := Checker())  # the TracerProvider of the program
run_the_agent()
print(checker.report())                            # what the command prints
assert checker.report().errors == []
```

Use `make_span` and `lint_span` in unit tests of custom instrumentation without the SDK.

## Versions of the conventions

- A span is checked by the version that its `schemaUrl` names, and otherwise by the latest release in the package. `brillq-signal conventions` lists the span types, the name templates and the versions.
- `--conventions 1.38` checks by another version. Give it twice, such as `--conventions 1.38 --conventions 1.40`, to see what has to change for the second one.
- It also takes a file. The one for the coming version is at https://raw.githubusercontent.com/brillQ-today/brillq-signal/conventions/coming.json.

## Show the result to a person

Save it as a page with a picture on top, one file that works offline, and give the person its path:

```bash
brillq-signal check traces.json --report traces.html
```

A name ending in `.svg` saves the picture alone.
