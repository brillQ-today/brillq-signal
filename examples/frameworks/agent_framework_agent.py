"""An agent of Microsoft's Agent Framework, which records its spans itself. Needs OPENAI_API_KEY."""

import asyncio

from agent_framework import Agent
from agent_framework.observability import enable_instrumentation
from agent_framework.openai import OpenAIChatClient
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
enable_instrumentation()


def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent = Agent(OpenAIChatClient(model="gpt-6.1-sol"), name="support", tools=[lookup_order])
asyncio.run(agent.run("Where is order 17?"))
print(checker.report())
