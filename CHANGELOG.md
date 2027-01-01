# Changelog

## 0.1.0

First public release.

- Bundled data from OpenTelemetry semantic-conventions-genai v0.1.0: attributes, deprecations, span types, provider refinements and the JSON schemas of message content, with a generator script that reads every version of the conventions. `--conventions FILE` checks by another version, and a weekly run on GitHub gives the data of the one that is being prepared.
- Span checks: required and recommended attributes, types, well-known values, deprecated and unknown attributes, span names and kinds, status and error type, message content by its official JSON schema, content capture.
- Trace checks: orphan spans, tool spans outside agents, missing service name.
- Measured against OpenTelemetry's own checker, on spans from 52 instrumentations that others wrote (`validation/`), by the release and by the coming version of the conventions.
- Two scores, completeness for what is missing and correctness for what is wrong, and `brillq-signal check` with text, Markdown and JSON output, `--strict`, `--min-completeness` and `--min-correctness`.
- Examples of traces in `examples/`, among them one that is complete and wrong.
- `make_span` and `lint_span` for tests of custom instrumentation.
- Agent Skill in `skills/brillq-signal`.
- `brillq-signal demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_signal` as a second way to start the tool.
- Visual reports: `brillq-signal check traces.json --report traces.html` saves the result as an animated picture (`.svg`) or a self-contained page (`.html`), in light and dark.
