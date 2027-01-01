"""The same agent of LangChain, with the spans that LangSmith makes of its traces. Needs OPENAI_API_KEY."""

import os

from langchain.agents import create_agent
from langchain_core.tracers.langchain import wait_for_all_tracers
from langchain_openai import ChatOpenAI
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider

from brillq_signal.otel import Checker

checker = Checker()
provider = TracerProvider(resource=Resource.create({"service.name": "support"}))
provider.add_span_processor(checker)
trace.set_tracer_provider(provider)
os.environ |= {"LANGSMITH_TRACING": "true", "LANGSMITH_TRACING_MODE": "otel"}


def lookup_order(number: int) -> str:
    """Says where an order is."""
    return "sent yesterday"


agent = create_agent(ChatOpenAI(model="gpt-6.1-sol"), [lookup_order], name="support")
agent.invoke({"messages": [("user", "Where is order 17?")]})
wait_for_all_tracers()  # LangSmith works in the background
print(checker.report())
