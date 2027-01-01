"""What recorded values say by themselves and together: numbers that their quantity cannot have, values that exclude one
another, and values that the conventions do not want.

Every rule stands on a sentence of the conventions or of another standard, or on what the quantity is, and that is
written next to it. Where nothing proves a mistake, nothing is said: a response may have more tokens than max_tokens, a
span may outlast its parent, and -1 as max_tokens or top_k means no limit to some servers.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from itertools import chain
from typing import Any

from . import repair
from .rules import Conventions
from .spans import Finding, Span

ANY = math.inf
LIMITS: dict[str, tuple[float, float, str]] = {
    # Port numbers have 16 bits, and 0 is reserved (RFC 6335, section 6).
    "server.port": (1, 65535, "a port is a number from 1 to 65535"),
    "client.port": (1, 65535, "a port is a number from 1 to 65535"),
    # "The status code of a response is a three-digit integer code" (RFC 9110, section 15). Some servers send 999.
    "http.response.status_code": (100, 999, "a status code has three digits"),
    "gen_ai.response.time_to_first_chunk": (0, ANY, "a time that passed is not negative"),
    # The scores of the tokens are divided by the temperature, and top-p is a share of their probability.
    "gen_ai.request.temperature": (0, ANY, "a temperature is not negative"),
    "gen_ai.request.top_p": (0, 1, "a share of the probability is a number from 0 to 1"),
    "gen_ai.request.choice.count": (1, ANY, "a request asks for one choice or more"),
    "gen_ai.embeddings.dimension.count": (1, ANY, "a vector has one dimension or more"),
}
COUNT = re.compile(r"The (?:total )?number of ")  # in these words the conventions describe what is counted
# What the caller asked for. A wrong number may be what the request really said, so it is a warning, and nothing is
# said about it when the request failed.
ASKED = ("gen_ai.request.", "gen_ai.embeddings.dimension.count")
FIRST_CHUNK, STREAM = "gen_ai.response.time_to_first_chunk", "gen_ai.request.stream"
REASONS, CHOICES = "gen_ai.response.finish_reasons", "gen_ai.request.choice.count"
CONVERSATION = "gen_ai.conversation.id"
ABSOLUTE = re.compile(r"[a-z][a-z0-9+.-]*:.", re.I)  # RFC 3986, section 3.1
# The signature of a signed address in the words of Amazon, Google and Azure, or a password in front of the host.
SECRET = re.compile(r"[?&](?:X-Amz-Signature|X-Goog-Signature|Signature|sig)=|^[a-z0-9+.-]+://[^/?#@]*:(?!REDACTED@)[^/?#@]+@", re.I)
# "Server domain name ...; otherwise, IP address or Unix domain socket name" is no URL and has no port behind it.
HOSTS = {"server.address": "server.port", "client.address": "client.port"}
MORE_THAN_HOST = re.compile(r"[a-z][a-z0-9+.-]*://|(?:localhost|(?:[\w-]+\.)+[\w-]+):\d+/?$", re.I)
Said = tuple[str, str, str, str, str]  # level, code, attribute, what it says and how to put it right


def judge(span: Span, right: set[str], rules: dict[str, Any], spec: dict[str, Any], conv: Conventions) -> Iterator[Finding]:
    """What the values of one span say. ``right`` names the attributes with the right name, type and form: of the
    others nobody knows what they say, and neither of one that this version of the conventions does not have. ``rules``
    is what the conventions ask of each attribute on this span, and ``spec`` describes its type."""
    attrs = {key: value for key, value in span.attributes.items() if key in right and key in conv["attributes"]}
    for level, code, key, message, fix in chain(_numbers(span, attrs, conv), _together(span, attrs, conv), _wanted(attrs, rules, spec, conv)):
        yield Finding(level, code, message, span.name, span.span_id, key, fix)


def _numbers(span: Span, attrs: dict[str, Any], conv: Conventions) -> Iterator[Said]:
    """Numbers outside of what their quantity can be."""
    for key, value in attrs.items():
        counted = COUNT.match(conv["attributes"][key].get("brief", ""))
        low, high, why = LIMITS.get(key, (0, ANY, "a number of things is not negative") if counted else (-ANY, ANY, ""))
        asked = key.startswith(ASKED)
        if why and not (low <= value <= high and math.isfinite(value)) and not (asked and span.error):
            yield ("warning" if asked else "error", "out-of-range", key, f"{key} is {value}, and {why if math.isfinite(value) else 'that is no number'}",
                   f"{repair.source(key, conv)}, or leave it out when {'the request sets none' if asked else 'it is not known'}")


def _together(span: Span, attrs: dict[str, Any], conv: Conventions) -> Iterator[Said]:
    """Values that cannot both be true."""
    words = " ".join(str(attrs.get(key)) for key in (conv.provider, "gen_ai.request.model", "gen_ai.response.model")).lower()
    larger: dict[str, tuple[int, str]] = {}  # for each total the largest part that is larger than the total
    for part, number in attrs.items():
        for whole in conv["attributes"][part].get("part_of", ()):  # "The value SHOULD be included in `...`"
            if 0 <= attrs.get(whole, ANY) < number:
                larger[whole] = max(larger.get(whole, (0, "")), (number, part))
    for whole, (number, part) in larger.items():
        if "cohere" not in words:  # there the totals hold what is billed, and the parts do not
            apart = "; some providers, such as Anthropic, count the cached tokens apart, and then they have to be added" if ".cache_" in part else ""
            yield "error", "contradiction", whole, f"{whole} is {attrs[whole]}, and {part}, which is a part of it, is {number}", f"record the total in {whole}, with all of its parts{apart}"
    if FIRST_CHUNK in attrs:
        first, lasted = attrs[FIRST_CHUNK], (span.end - span.start) / 1e9
        # "Time from the start of a logical inference operation to the first chunk", and the span lasts until the response
        # is complete. The two times may come from different clocks, so a small difference says nothing.
        if 0 < span.start < span.end and first > 1.1 * lasted + 0.1:
            yield ("error", "contradiction", FIRST_CHUNK, f"{FIRST_CHUNK} is {first:g} seconds, and the whole span lasted {lasted:g}",
                   f"record seconds and not milliseconds: {first / 1000:g}" if 10 * lasted < first <= 1000 * lasted else
                   "record the seconds from the start of the request to the first chunk")
        if attrs.get(STREAM) is False:  # only a "streaming response" has a first chunk
            yield ("error", "contradiction", STREAM, f"{STREAM} is false, and {FIRST_CHUNK} says that the response came in chunks",
                   f"record {STREAM} = true, or leave {FIRST_CHUNK} out")
    reasons, choices = attrs.get(REASONS) or (), attrs.get(CHOICES, ANY)
    if any(not reason.strip() for reason in reasons):  # "SHOULD report `error` for that position instead of omitting it"
        yield "warning", "wrong-value", REASONS, f"{REASONS} holds an empty text, which is no reason", 'record "error" for a choice that came without a reason'
    # "Values correspond to generations in the same order as the returned choices". A text completion has choices for each of its prompts.
    elif len(reasons) > choices > 0 and attrs.get("gen_ai.operation.name") in ("chat", "generate_content"):
        yield "warning", "contradiction", REASONS, f"{REASONS} holds {len(reasons)} reasons, and {CHOICES} is {choices}", "record one reason for each choice"
    # "GenAI spans ... related to AWS Bedrock should have the `gen_ai.provider.name` set to `aws.bedrock`".
    provider, bedrock = attrs.get(conv.provider), next((key for key in attrs if key.startswith("aws.bedrock.")), "")
    if bedrock and provider not in (None, "aws.bedrock"):
        yield ("warning", "contradiction", conv.provider, f"{conv.provider} is {provider!r}, and {bedrock} belongs to AWS Bedrock",
               f'record {conv.provider} = "aws.bedrock" when the request goes to AWS Bedrock, and leave {bedrock} out when it does not')
    conversation, session = (str(attrs.get(key) or "").lower().replace("-", "") for key in (CONVERSATION, "gen_ai.realtime_session.id"))
    if conversation and conversation == session:  # "MUST NOT use `gen_ai.conversation.id` as a realtime session identifier"
        yield "warning", "wrong-value", CONVERSATION, f"{CONVERSATION} is the id of the realtime session", "record the id of the conversation, or leave it out when there is none"
    if conversation and conversation == span.trace_id.lower():  # "a trace identifier ... SHOULD NOT be used as a fallback value"
        yield "info", "trace-as-conversation", CONVERSATION, f"{CONVERSATION} is the id of the trace", "leave it out when the application knows no conversation"


def _wanted(attrs: dict[str, Any], rules: dict[str, Any], spec: dict[str, Any], conv: Conventions) -> Iterator[Said]:
    """Values that the conventions rule out, and attributes that they do not want on this type of span."""
    for key, value in attrs.items():
        meta, rule = conv["attributes"][key], rules.get(key, {})
        when = rule.get("when", {})
        if value in meta.get("never", ()):  # "instrumentations SHOULD NOT set it to `false`"
            yield "warning", "not-wanted", key, f"{key} is {str(value).lower()}, and the conventions only record it when it is {str(not value).lower()}", "leave it out"
        elif spec.get("no_usage") and key.startswith("gen_ai.usage."):  # "SHOULD NOT report token usage ... for this operation"
            yield ("warning", "not-wanted", key, f"{key} counts tokens again that the span of the original request has counted", "leave it out")
        elif when.get("only") and attrs.get("mcp.method.name") not in when["methods"]:  # "and SHOULD NOT be set otherwise"
            yield "warning", "not-wanted", key, f"{key} is only wanted on spans of {' and '.join(when['methods'])}", "leave it out"
        elif "value" in rule and value != rule["value"]:  # "MUST be set to `...`" or "SHOULD be set to `...`"
            yield "warning", "wrong-value", key, f"{key} is {value!r}, and on these spans it is {rule['value']!r}", f'record "{rule["value"]}"'
        elif key in HOSTS and MORE_THAN_HOST.match(value):
            yield "warning", "wrong-value", key, f"{key} is more than the name of a host", f"record the host alone, such as \"api.example.com\", and the port in {HOSTS[key]}"
        elif meta.get("uri") and not ABSOLUTE.match(value):  # "An absolute URI ..."
            yield "warning", "wrong-value", key, f"{key} is no absolute address: no scheme such as https: stands in front", "record the whole address"
        elif meta.get("uri") and SECRET.search(value):  # "NOT RECOMMENDED to embed credentials, such as signed URL query parameters"
            yield "warning", "not-wanted", key, f"{key} holds a signature or a password, and whoever reads the trace can use it", "record the address without it"
