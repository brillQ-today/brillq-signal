"""An agent of Pydantic AI, which records its spans itself. Needs OPENAI_API_KEY."""

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from pydantic_ai import Agent

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
Agent.instrument_all()

agent = Agent("openai:gpt-6.1-sol", name="support")


@agent.tool_plain
def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent.run_sync("Where is order 17?")
print(checker.report())
