"""An agent of the OpenAI Agents SDK. The spans come from two packages of OpenTelemetry: one for the SDK, which registers
itself with add_trace_processor, and one for the calls of the model. Needs OPENAI_API_KEY."""

from agents import Agent, Runner, function_tool
from opentelemetry import trace
from opentelemetry.instrumentation.genai.openai import OpenAIInstrumentor
from opentelemetry.instrumentation.genai.openai_agents import OpenAIAgentsInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
OpenAIInstrumentor().instrument()
OpenAIAgentsInstrumentor().instrument()


@function_tool
def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent = Agent("support", model="gpt-6.1-sol", tools=[lookup_order])
Runner.run_sync(agent, "Where is order 17?")
print(checker.report())
