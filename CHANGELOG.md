# Changelog

## 0.1.0

First public release.

- Bundled data from OpenTelemetry semantic-conventions-genai v0.1.0, and from the general conventions v1.28.0 to v1.41.1: attributes, deprecations, span types, provider refinements and the JSON schemas of message content, with a generator script that reads every version. A span is checked by the version that its `schemaUrl` names, or by the one that `--conventions` names. Given more than once, `--conventions` says what has to change for the next version. A weekly run on GitHub gives the data of the one that is being prepared.
- OTLP JSON is read by the letter of the format: ids, times, enums, and one value of the right kind for each attribute. What the format forbids, such as `17.7` or `true` as an `intValue`, is an error and is not converted.
- Span checks: required and recommended attributes, types, well-known values, deprecated and unknown attributes, span names and kinds, status and error type, message content by its official JSON schema, content capture.
- Checks of what the values say: numbers that cannot be true, values that contradict each other, and values that the conventions rule out.
- Trace checks: ids that are used twice, circles, orphan spans, tool spans outside agents, missing service name.
- A repair for every finding, in `Finding.fix`, in all outputs and in the report: the name, the value or the form to write instead.
- `brillq_signal.otel.Checker` checks the spans of a running program, in a test or in production, for everything that records them with the OpenTelemetry SDK for Python (extra `otel`).
- Programs with Pydantic AI, LangChain, LangSmith, the OpenAI Agents SDK, LlamaIndex, Microsoft Agent Framework, Google ADK and Strands in `examples/frameworks/`, and what their spans lack.
- Measured against OpenTelemetry's own checker, on spans from 52 instrumentations that others wrote (`validation/`), by the release and by the coming version of the conventions, in problems and in kinds of problems. The reader of OTLP JSON is measured with the tests that protobuf has for its own parsers.
- Two scores, completeness for what is missing and correctness for what is wrong, and `brillq-signal check` with text, Markdown and JSON output, `--strict`, `--min-completeness` and `--min-correctness`.
- Examples of traces in `examples/`, among them one that is complete and wrong, and one that follows an earlier version of the conventions.
- `make_span` and `lint_span` for tests of custom instrumentation.
- Agent Skill in `skills/brillq-signal`.
- `brillq-signal demo`: a tour on built-in sample data that needs no setup, and an overview when the command is run without arguments.
- Coloured output on terminals (switched off by `NO_COLOR`), one-line messages instead of tracebacks for wrong input, and `python -m brillq_signal` as a second way to start the tool.
- Visual reports: `brillq-signal check traces.json --report traces.html` saves the result as an animated picture (`.svg`) or a self-contained page (`.html`), in light and dark.
