"""An agent of LangChain, with spans from OpenTelemetry's package opentelemetry-instrumentation-genai-langchain. Needs
OPENAI_API_KEY."""

from langchain.agents import create_agent
from langchain_openai import ChatOpenAI
from opentelemetry import trace
from opentelemetry.instrumentation.genai.langchain import LangChainInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
LangChainInstrumentor().instrument()


def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent = create_agent(ChatOpenAI(model="gpt-6.1-sol"), [lookup_order], name="support")
agent.invoke({"messages": [("user", "Where is order 17?")]})
print(checker.report())
