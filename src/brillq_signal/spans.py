"""What a span is, what is said about it, and spans from plain Python values."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any

# Findings about something that is not there. All other errors and warnings are about something that is there and wrong.
MISSING = {"missing-required", "missing-conditional", "missing-recommended", "missing-error-type", "missing-service-name"}
INT64 = (-2**63, 2**63 - 1)  # what a whole number in an attribute can be
HALF = re.compile("[\ud800-\udfff]")  # half of a surrogate pair is no character, and no exporter can write it
CUT = "shorten texts between two characters, not inside of one"  # how such a half comes about


def printable(text: str) -> str:
    """Names from a trace on one line, without characters that a terminal acts on or cannot print."""
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff]+", " ", text)


def counted(number: object, word: str) -> str:
    """``1 row`` or ``2 rows``."""
    return f"{number} {word}{'s' * (str(number) != '1')}"


def blank(value: Any) -> bool:
    """Whether an attribute with this value counts as missing: it has none, or it says nothing."""
    return value is None or value == [] or (isinstance(value, str) and not value.strip())


@dataclass
class Finding:
    """One thing that is missing, that is wrong or that is worth a look, and how to put it right."""

    level: str  # error, warning, info
    code: str
    message: str
    span: str = ""
    span_id: str = ""
    attribute: str = ""  # what it is about: an attribute, or a field of the span such as traceId
    fix: str = ""  # what to write instead, or what to do

    @property
    def about(self) -> str:
        """What the finding says: that something is "missing", that something recorded is "wrong", or a "note"."""
        return "note" if self.level == "info" else "missing" if self.code in MISSING else "wrong"

    def to_dict(self) -> dict[str, str]:
        return {**asdict(self), "about": self.about}

    def __str__(self) -> str:
        where = f"[{self.span}] " if self.span else ""
        said = printable(f"{self.level.upper():7} {self.code}: {where}{self.message}")
        return f"{said}\n{'fix':>7}: {printable(self.fix)}" if self.fix else said


@dataclass
class Span:
    """One span. ``types`` holds the type with which each attribute was recorded."""

    name: str
    kind: str
    attributes: dict[str, Any]
    types: dict[str, str] = field(default_factory=dict)
    span_id: str = ""
    parent_id: str = ""
    trace_id: str = ""
    error: bool = False
    resource: dict[str, Any] = field(default_factory=dict)
    ok: bool = False  # the status was set to OK, which is something else than leaving it unset
    start: int = 0  # nanoseconds since 1970, 0 when it is not known
    end: int = 0
    schema_url: str = ""  # names the version of the conventions that the instrumentation follows
    dropped: int = 0  # attributes that the limits of the SDK left out
    broken: list[Finding] = field(default_factory=list)  # what breaks the format, found while the span was read


def list_type(kinds: set[str]) -> str:
    """The type of a list: string[] when all items are strings, array when it is empty, mixed[] otherwise."""
    if "invalid" in kinds:
        return "invalid"
    return f"{next(iter(kinds))}[]" if len(kinds) == 1 else "mixed[]" if kinds else "array"


def _recorded(value: Any, unfit: list[tuple[str, str]]) -> tuple[Any, str]:
    """A value and its type as the SDK for Python records them. A bool is no number, a member of an enum that is a text
    or a number too is only that, and what OpenTelemetry does not know, such as a date, becomes text. ``unfit`` gets
    what no exporter can write, and how to put it right."""
    if isinstance(value, bool):
        return value, "boolean"
    if isinstance(value, int):
        if INT64[0] <= value <= INT64[1]:
            return int(value), "int"
        unfit.append(("a whole number that does not fit into 64 bits", "record a smaller number, or text"))
        return value, "invalid"
    if isinstance(value, float):
        return float(value), "double"
    if isinstance(value, str):
        if not HALF.search(value):
            return str.__str__(value), "string"
        unfit.append(("a text with half of a surrogate pair, which is no character", CUT))
        return value, "invalid"
    if isinstance(value, (bytes, bytearray)):
        return value, "bytes"
    if isinstance(value, Mapping):
        pairs = {str(key): _recorded(item, unfit) for key, item in value.items()}
        return {key: item for key, (item, _) in pairs.items()}, "invalid" if "invalid" in {kind for _, kind in pairs.values()} else "map"
    if isinstance(value, Sequence):
        items = [_recorded(item, unfit) for item in value]
        return [item for item, _ in items], list_type({kind for _, kind in items})
    return (None, "empty") if value is None else (str(value), "string")


def span_of(name: str, kind: str, attributes: dict[str, Any], **more: Any) -> Span:
    """A span whose attributes are plain Python values."""
    span = Span(name, kind, {}, **more)
    for key, value in attributes.items():
        unfit: list[tuple[str, str]] = []
        span.attributes[key], span.types[key] = _recorded(value, unfit)
        span.broken += [Finding("error", "wrong-format", f"{key} holds {what}", name, span.span_id, key, fix) for what, fix in unfit[:1]]
    return span


def make_span(name: str, attributes: dict[str, Any], *, kind: str = "client", error: bool = False, ok: bool = False) -> Span:
    """A span from plain Python values, for tests of your own instrumentation. Without error and ok its status is unset."""
    return span_of(name, kind.lower().removeprefix("span_kind_"), attributes, error=error, ok=ok, resource={"service.name": "test"})
