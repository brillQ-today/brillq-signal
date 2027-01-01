---
name: brillq-signal
description: Check and fix the OpenTelemetry GenAI instrumentation of an AI agent or LLM application with the brillq-signal command. Use when adding or reviewing tracing for model calls, agents, tools or MCP, when token or cost data is missing from traces, or when asked whether telemetry follows the GenAI semantic conventions.
license: Apache-2.0
compatibility: Requires Python 3.10+ and the brillq-signal package (pip install git+https://github.com/brillQ-today/brillq-signal).
---

# Checking GenAI telemetry

## Steps

1. Get an OTLP JSON export of a representative run (OpenTelemetry Collector `file` exporter, or the JSON export of the tracing tool in use).
2. Run `brillq-signal check traces.json --markdown`. It gives two scores: completeness, for attributes that are missing, and correctness, for values that are there and wrong. Judge and report them apart: 100 for completeness says nothing about wrong types or names.
3. Fix in this order:
   - errors: missing required attributes (`gen_ai.operation.name`, `gen_ai.provider.name`), wrong attribute types, failed spans without `error.type`, and message content that breaks its JSON schema (`wrong-content` names the place, such as `[0].parts is missing`);
   - the status: `ERROR` together with `error.type` when the operation failed, otherwise unset, never `OK`;
   - deprecated attributes: rename to the replacement given;
   - unknown attributes with a suggested name: usually a typo;
   - span names and kinds: follow the template shown (`{operation} {model}`, `execute_tool {tool}`);
   - missing recommended attributes, above all token usage (`gen_ai.usage.input_tokens`, `gen_ai.usage.output_tokens`).
4. Treat `content-captured` notes as a question for a person: recording prompts and answers may expose personal data.
5. Add `brillq-signal check ... --min-completeness <current score> --min-correctness <current score>` to CI so that neither score goes down.

## Notes

- `brillq-signal conventions` lists span types and name templates.
- `--conventions FILE` checks by another version of the conventions. The file for the coming version is at https://raw.githubusercontent.com/brillQ-today/brillq-signal/conventions/coming.json.
- Use `make_span` and `lint_span` in unit tests of custom instrumentation.

## Show the result to a person

Save it as a page with a picture on top, one file that works offline, and give the person its path:

```bash
brillq-signal check traces.json --report traces.html
```

A name ending in `.svg` saves the picture alone.
