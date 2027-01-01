"""An agent of LlamaIndex. The spans come from two packages of OpenTelemetry: one for LlamaIndex and one for the calls of
the model. Needs OPENAI_API_KEY."""

import asyncio

from llama_index.core.agent.workflow import FunctionAgent
from llama_index.llms.openai import OpenAI
from opentelemetry import trace
from opentelemetry.instrumentation.genai.llama_index import LlamaIndexInstrumentor
from opentelemetry.instrumentation.genai.openai import OpenAIInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
OpenAIInstrumentor().instrument()
LlamaIndexInstrumentor().instrument()


def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


async def main() -> None:
    agent = FunctionAgent(name="support", llm=OpenAI("gpt-6.1-sol"), tools=[lookup_order])
    await agent.run("Where is order 17?")


asyncio.run(main())
print(checker.report())
