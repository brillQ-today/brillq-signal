"""An agent of Strands, which records its spans itself. Needs OPENAI_API_KEY."""

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from strands import Agent, tool
from strands.models.openai import OpenAIModel

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)


@tool
def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent = Agent(OpenAIModel(model_id="gpt-6.1-sol"), name="support", tools=[lookup_order], callback_handler=None)
agent("Where is order 17?")
print(checker.report())
