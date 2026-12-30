"""The picture and the report of checked traces: which attributes each span carries and which are missing."""

from __future__ import annotations

from collections.abc import Sequence

from ._stage import Stage, cell, grid, page, section, text_width
from .lint import Finding, Report, Span, conventions, lint_span

_SAID = {"missing-required": "required, not there", "missing-error-type": "failed, and nobody knows why", "wrong-type": "wrong type",
         "deprecated-attribute": "outdated name", "unknown-attribute": "no such attribute", "missing-recommended": "gaps in the record",
         "span-name": "misnamed", "span-kind": "wrong kind", "enum-case": "misspelt value", "missing-conditional": "a piece is missing",
         "wrong-content": "content breaks its schema", "missing-error-status": "an error without the status",
         "status-ok": "OK is not for libraries", "content-captured": "message text recorded"}
_ORDER = {"error": 0, "warning": 1, "info": 2}


def _tree(spans: Sequence[Span]) -> list[tuple[Span, int]]:
    """The spans in tree order with their depth."""
    children: dict[tuple[str, str], list[Span]] = {}
    known = {(s.trace_id, s.span_id) for s in spans if s.span_id}
    roots = []
    for span in spans:
        parent = (span.trace_id, span.parent_id)
        if span.parent_id and parent in known and span.parent_id != span.span_id:
            children.setdefault(parent, []).append(span)
        else:
            roots.append(span)
    out: list[tuple[Span, int]] = []
    seen: set[int] = set()
    for start in [*roots, *spans]:  # the second pass reaches spans whose parents form a circle
        stack = [(start, 0)]
        while stack:
            span, depth = stack.pop()
            if id(span) in seen:
                continue
            seen.add(id(span))
            out.append((span, depth))
            stack += [(child, depth + 1) for child in reversed(children.get((span.trace_id, span.span_id), []))]
    return out


def _worst(findings: Sequence[Finding]) -> Finding | None:
    telling = [f for f in findings if f.level != "info" or f.code == "content-captured"]
    return min(telling, key=lambda f: (_ORDER[f.level], list(_SAID).index(f.code) if f.code in _SAID else 99), default=None)


def draw(report: Report, spans: Sequence[Span]) -> Stage:
    """Draw the trace as a tree. Every square is an attribute the conventions ask for: filled when it is there."""
    score = f"{report.coverage:.0f} out of 100"
    if not report.genai_spans:
        verdict, marked, good = "No GenAI spans in these traces.", "No GenAI spans", False
    elif report.errors:
        verdict, marked, good = f"This trace scores {score}: {len(report.errors)} errors to fix.", score, False
    else:
        verdict, marked, good = f"This trace scores {score}, without an error.", score, report.coverage >= 80
    rows = _tree(spans)
    checked = {id(span): lint_span(span) for span, _ in rows}
    if len(rows) > 9:
        rank = sorted(rows, key=lambda r: min((_ORDER[f.level] for f in checked[id(r[0])][0]), default=3))[:9]
        rows = [r for r in rows if r in rank]
    row = 62.0
    stage = Stage(1200, int(290 + row * max(3, len(rows))), f"brillQ Signal: {verdict}", "The spans of the trace with the attributes that are present and missing.")
    top = stage.heading("Signal", verdict, marked, f"OpenTelemetry GenAI conventions {conventions()['version']}", "good" if good else "bad", 1080) + 20
    centre = (1062.0, top + 92)
    stage.ring(centre, 66, "faint", 13, 0.4)
    stage.ring(centre, 66, "gold" if good else "red", 13, 0.8, report.coverage / 100, 1.2)
    stage.text(centre[0], centre[1] + 15, f"{report.coverage:.0f}", 42, anchor="middle", at=1.0)
    places: dict[tuple[str, str], tuple[float, float]] = {}
    for number, (span, depth) in enumerate(rows):
        findings, counts = checked[id(span)]
        y = top + 26 + row * number
        x = 60 + 34.0 * min(depth, 5)
        at = 0.4 + number * 0.22
        above = places.get((span.trace_id, span.parent_id))
        if above:
            stage.path(f"M{above[0] + 9:.1f} {above[1] + 12:.1f}V{y - 5 if x > above[0] else y - 20:.1f}" + (f"H{x - 6:.1f}" if x > above[0] else ""), "ink", 1.8, at, 0.4)
        places[span.trace_id, span.span_id] = (x, y)
        stage.text(x, y, span.name or "(no name)", 17, at=at + 0.1, limit=330 - x + 60)
        if span.error:
            stage.cross(x - 14 if not above else 414, y - 6, 12, "red", at + 0.3)
        slots = ([("ink", True)] * counts["required_present"] + [("red", False)] * (counts["required"] - counts["required_present"])
                 + [("gold", True)] * counts["recommended_present"] + [("soft", False)] * (counts["recommended"] - counts["recommended_present"]))
        for place, (colour, there) in enumerate(slots[:22]):
            size = 15.0
            left = 440 + place * (size + 5)
            if there:
                stage.box(left, y - 14, size, size, "ink", colour, 1.2, at + 0.2 + place * 0.03)
            else:
                stage.box(left, y - 14, size, size, colour, "none", 1.6, at + 0.2 + place * 0.03)
        if not slots:
            stage.text(440, y, "not a GenAI span", 15, colour="soft", at=at + 0.2)
        worst = _worst(findings)
        if worst is not None:
            right = 440 + 20 * max(len(slots[:22]), 1) + 16
            stage.note(right if slots else 590, y + 1, _SAID.get(worst.code, worst.code.replace("-", " ")), 24,
                       "red" if worst.level == "error" else "goldtext", at + 0.8, -2)
        elif slots:
            stage.tick(440 + 20 * len(slots[:22]) + 14, y - 3, 18, "green", at + 0.8)
    y = top + 26 + row * max(3, len(rows)) + 14
    x = 60.0
    for colour, there, words in (("ink", True, "required"), ("red", False, "required, missing"), ("gold", True, "recommended"), ("soft", False, "recommended, missing")):
        stage.box(x, y - 13, 15, 15, "ink" if there else colour, colour if there else "none", 1.3, 1.8)
        stage.text(x + 24, y, words, 15, colour="soft", at=1.8)
        x += 54 + text_width(words, 15)
    return stage


def html(report: Report, spans: Sequence[Span]) -> str:
    """The HTML report: the picture, the findings by kind and every finding with its span."""
    facts: list[tuple[str, object]] = [("Coverage", f"{report.coverage:.0f}/100"), ("Spans", report.spans), ("GenAI spans", report.genai_spans),
                                       ("Errors", len(report.errors)), ("Warnings", len(report.warnings))]
    tones = {"error": "bad", "warning": "warn", "info": "soft"}
    ordered = sorted(report.findings, key=lambda f: (_ORDER[f.level], f.code, f.span))
    rows = [[cell(f.level, tones[f.level]), cell(f.code), cell(f.span, "code"), cell(f.message)] for f in ordered]
    kinds = [[cell(name, "code"), cell(count)] for name, count in sorted(report.by_type.items())]
    return page(draw(report, spans), facts, [
        section("What to fix", grid(["Level", "Finding", "Span", "What to do"], rows) if rows else "<p>Nothing.</p>"),
        section("Span types", grid(["Type", "Spans"], kinds) if kinds else "<p>No GenAI spans.</p>")], "brillq-signal")
