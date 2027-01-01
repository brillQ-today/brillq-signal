"""An agent of Google's Agent Development Kit, which records its spans itself. Needs GOOGLE_API_KEY."""

import asyncio

from google.adk.agents import LlmAgent
from google.adk.runners import InMemoryRunner
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from brillq_signal import conventions
from brillq_signal.otel import Checker

checker = Checker(against=conventions())  # the latest release, and not v1.36.0, which the kit names in its spans
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)


def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent = LlmAgent(name="support", model="gemini-3.5-flash", tools=[lookup_order])
asyncio.run(InMemoryRunner(agent=agent).run_debug("Where is order 17?", quiet=True))
print(checker.report())
