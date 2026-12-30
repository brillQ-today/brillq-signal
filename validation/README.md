# Does brillQ Signal report what OpenTelemetry's own checker reports?

This is the plan of the measurement. It was written before brillQ Signal saw a single span of the data.

**Questions**

1. On spans from instrumentations that other people wrote: how many of the problems that OpenTelemetry's own checker finds does `brillq-signal lint` find as well?
2. How many of the problems that brillQ Signal reports are confirmed by that checker, or by the text of the conventions?

**Data.** The test suites of the GenAI instrumentations of OpenTelemetry (`open-telemetry/opentelemetry-python-genai`), OpenLLMetry (`traceloop/openllmetry`), Logfire (`pydantic/logfire`) and Pydantic AI (`pydantic/pydantic-ai`). These suites replay recorded answers of the real providers. A pytest plugin writes down every span as the instrumentation hands it to its exporter. What the suites themselves expect of the spans is not used.

**Reference.** `weaver registry live-check` with the registry of the conventions v0.1.0 and the GenAI policies of `open-telemetry/semantic-conventions-conformance`, in the versions that the release v0.1.0 pins in its `versions.env`.

**Unit.** One problem is one combination of package, operation, kind and subject, such as "openai, chat, missing, server.address". A suite repeats the same span many times, and whoever maintains the instrumentation has one thing to correct. A problem is found when brillQ Signal reports it on every span on which the checker reports it.

**Kinds.** Name that the conventions do not have, deprecated name, wrong type, value outside the list, expected attribute missing, name of the span, kind of the span, error and `error.type` that do not agree, status OK set by an instrumentation, message content that breaks its schema.

**Left out.** The checker's remark that an attribute is not stable, because it holds for every GenAI attribute, and attributes outside the namespaces that the GenAI conventions define, because brillQ Signal does not judge them.

**Levels.** For question 1 a finding of brillQ Signal counts at any level. For question 2 errors and warnings count, because only they ask for a correction.

**Two halves.** Within each project the packages are sorted by the SHA-256 of their name. The first half is for development, the second half is published. Corrections of the library are made with the first half in view only.

**Settings.** Both tools run with their defaults.
