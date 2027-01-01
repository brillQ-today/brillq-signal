# The conventions as they stand today

The OpenTelemetry semantic conventions for GenAI are still in development. Every week brillQ Signal reads the last release and what is being prepared after it, and checks 13,146 spans of 52 instrumentations by both, side by side with OpenTelemetry's own checker.

**All is well.** The package carries the last release, v0.1.0, and both versions are read completely.

| Conventions | Problems of the checker that brillQ Signal finds | Problems of brillQ Signal that hold | Data |
|---|---:|---:|---|
| [v0.1.0](https://github.com/open-telemetry/semantic-conventions-genai/tree/d0e74ba6c48bcc4ded473b1828a8212f06b23753), 2026-11-21 | 829 of 855, 97.0% | 674 of 691, 97.5% | [`release.json`](release.json) |
| [v0.2.0-unreleased](https://github.com/open-telemetry/semantic-conventions-genai/tree/753c589d59b8e5d3224059f5579ed4d460d3da5d), 2026-12-29 | 894 of 927, 96.4% | 670 of 686, 97.7% | [`coming.json`](coming.json) |

How this is measured: [validation/README.md](https://github.com/brillQ-today/brillq-signal/blob/main/validation/README.md). There the figures are those of one half of the packages, here those of all.

## Check your traces by v0.2.0-unreleased

```bash
curl -LO https://raw.githubusercontent.com/brillQ-today/brillq-signal/conventions/coming.json
brillq-signal check traces/*.json --conventions coming.json
```

## What v0.1.0 and v0.2.0-unreleased ask of a span

| | v0.1.0 | v0.2.0-unreleased |
|---|---|---|
| `gen_ai.agent.invocation.root` | unknown | an attribute, boolean |
| `gen_ai.memory.query.text_ref` | unknown | an attribute, string |
| `gen_ai.memory.records_ref` | unknown | an attribute, string |
| `gen_ai.prompt.variables_ref` | unknown | an attribute, string |
| `gen_ai.provider.name` | 17 values | also `oracle_cloud.generative_ai` |
| `gen_ai.request.service_tier` | unknown | an attribute, string |
| `gen_ai.response.cached` | unknown | an attribute, boolean |
| `gen_ai.response.service_tier` | unknown | an attribute, string |
| `gen_ai.retrieval.documents_ref` | unknown | an attribute, string |
| `gen_ai.retrieval.query.text_ref` | unknown | an attribute, string |
| `gen_ai.tool.call.arguments_ref` | unknown | an attribute, string |
| `gen_ai.tool.call.result_ref` | unknown | an attribute, string |
| `openai.request.service_tier` | an attribute | outdated, `gen_ai.request.service_tier` takes its place |
| `openai.response.service_tier` | an attribute | outdated, `gen_ai.response.service_tier` takes its place |
| `gen_ai.response.cached` on `gen_ai.client.embeddings` spans | not asked for | recommended under a condition |
| kind of `gen_ai.client.inference` spans | client, or internal in the same process | client |
| `gen_ai.request.service_tier` on `gen_ai.client.inference` spans | not asked for | required under a condition |
| `gen_ai.response.cached` on `gen_ai.client.inference` spans | not asked for | recommended under a condition |
| `gen_ai.response.service_tier` on `gen_ai.client.inference` spans | not asked for | required under a condition |
| `gen_ai.provider.name` on `gen_ai.client.invoke_agent` spans | required | required under a condition |
| `gen_ai.usage.cache_read.input_tokens` on `gen_ai.fetch_response.client` spans | not asked for | recommended under a condition |
| `gen_ai.usage.cache_write.input_tokens` on `gen_ai.fetch_response.client` spans | not asked for | recommended under a condition |
| `gen_ai.usage.input_tokens` on `gen_ai.fetch_response.client` spans | not asked for | recommended |
| `gen_ai.usage.output_tokens` on `gen_ai.fetch_response.client` spans | not asked for | recommended |
| `gen_ai.usage.reasoning.output_tokens` on `gen_ai.fetch_response.client` spans | not asked for | recommended under a condition |
| `gen_ai.agent.invocation.root` on `gen_ai.invoke_agent.internal` spans | not asked for | required under a condition |
| `gen_ai.output.type` on `gen_ai.invoke_agent.internal` spans | required under a condition | not asked for |
| `gen_ai.request.choice.count` on `gen_ai.invoke_agent.internal` spans | required under a condition | not asked for |
| `gen_ai.request.frequency_penalty` on `gen_ai.invoke_agent.internal` spans | recommended under a condition | not asked for |
| `gen_ai.request.max_tokens` on `gen_ai.invoke_agent.internal` spans | recommended under a condition | not asked for |
| `gen_ai.request.presence_penalty` on `gen_ai.invoke_agent.internal` spans | recommended under a condition | not asked for |
| `gen_ai.request.seed` on `gen_ai.invoke_agent.internal` spans | required under a condition | not asked for |
| `gen_ai.request.stop_sequences` on `gen_ai.invoke_agent.internal` spans | recommended under a condition | not asked for |
| `gen_ai.request.temperature` on `gen_ai.invoke_agent.internal` spans | recommended under a condition | not asked for |
| `gen_ai.request.top_p` on `gen_ai.invoke_agent.internal` spans | recommended under a condition | not asked for |
| kind of `gen_ai.memory.client` spans | client, or internal in the same process | client |
| `gen_ai.request.frequency_penalty` on `gen_ai.realtime_inference.client` spans | not asked for | recommended |
| `gen_ai.request.presence_penalty` on `gen_ai.realtime_inference.client` spans | not asked for | recommended |
| `gen_ai.request.seed` on `gen_ai.realtime_inference.client` spans | not asked for | required under a condition |
| `gen_ai.request.temperature` on `gen_ai.realtime_inference.client` spans | not asked for | recommended |
| `gen_ai.request.top_k` on `gen_ai.realtime_inference.client` spans | not asked for | required under a condition |
| `gen_ai.request.top_p` on `gen_ai.realtime_inference.client` spans | not asked for | recommended |
| `error.type` on `a2a.grpc.server` spans | not asked for | recommended |
| `rpc.status_code` on `a2a.grpc.server` spans | not asked for | required |
| `rpc.system.name` on `a2a.grpc.server` spans | not asked for | recommended |
| `server.address` on `a2a.grpc.server` spans | not asked for | recommended |
| `server.port` on `a2a.grpc.server` spans | not asked for | required under a condition |
| `aws.bedrock.guardrail.id` on `aws.bedrock.gen_ai.client.inference` spans | required | required under a condition |
| `gen_ai.response.service_tier` on `openai.fetch_response.client` spans | not asked for | required under a condition |
