"""The picture and the report of checked traces: what is missing, and what is there and wrong, kept apart."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence

from ._stage import Stage, cell, fit, grid, page, section, text_width
from .lint import Report, Tally
from .spans import Finding, Span

_SAID = {"wrong-format": "no valid OTLP", "wrong-type": "wrong type", "wrong-content": "breaks its schema", "wrong-value": "wrong value",
         "deprecated-attribute": "outdated name", "outdated-value": "outdated value", "unknown-attribute": "no such attribute",
         "enum-case": "misspelt", "unknown-operation": "no such operation", "out-of-range": "cannot be true",
         "contradiction": "contradicts the rest", "not-wanted": "does not belong here", "broken-tree": "breaks the tree",
         "span-name": "misnamed", "span-kind": "wrong kind", "status-not-error": "an error without the status", "status-ok": "OK is not for libraries"}
_ORDER = {"error": 0, "warning": 1, "info": 2}
_NAMES, _THERE, _RIGHT = 60.0, 384.0, 752.0  # where the three columns begin
_ROOM = {_THERE: 15, _RIGHT: 19}  # so many squares fit into a column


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


def verdict(report: Report) -> tuple[str, str]:
    """The result in a sentence, and the part of it that matters most."""
    if not report.asked:
        return "Nothing in these traces can be judged.", "Nothing"
    lacks = f"{report.missing} of {report.asked} attributes {'is' if report.missing == 1 else 'are'} missing"
    wrong = f"{report.wrong} of {report.values} values {'is' if report.wrong == 1 else 'are'} wrong"
    if report.missing and report.wrong:
        return f"{lacks}, and {wrong}.", wrong
    if report.wrong:
        return f"Nothing is missing, but {wrong}.", wrong
    if report.missing:
        return f"{lacks}. What is there is right.", lacks
    return "This trace is complete and correct.", "complete and correct"


def _gauge(stage: Stage, x: float, y: float, name: str, score: float, colour: str, words: str) -> None:
    """One of the two scores: a ring, what it stands for, and the numbers behind it."""
    stage.ring((x + 42, y), 37, "faint", 9, 0.4)
    stage.ring((x + 42, y), 37, colour, 9, 0.7, score / 100, 1.2)
    shown = f"{int(score)}"  # rounded down like the score itself
    stage.text(x + 42, y + 9, shown, 25, anchor="middle", at=0.9)
    stage.text(x + 98, y - 6, name, 27, at=0.5)
    stage.text(x + 98, y + 20, words, 16, colour="soft", at=0.6)


def _square(stage: Stage, x: float, y: float, kind: str, at: float) -> None:
    edge, fill = {"required": ("ink", "ink"), "recommended": ("ink", "gold"), "no required": ("red", "none"), "no recommended": ("soft", "none"),
                  "right": ("green", "greenwash"), "wrong": ("red", "redwash")}[kind]
    stage.box(x, y - 14, 15, 15, edge, fill, 1.5 if fill == "none" else 1.2, at)
    if kind == "wrong":
        stage.cross(x + 7.5, y - 6.5, 17, "red", at + 0.1)


def _squares(stage: Stage, x: float, y: float, kinds: list[str], at: float) -> float:
    """A square for each of them, as many as there is room for. Returns where the row ends."""
    shown = kinds if len(kinds) <= _ROOM[x] else kinds[:_ROOM[x] - 1]
    for place, kind in enumerate(shown):
        _square(stage, x + 20 * place, y, kind, at + place * 0.03)
    end = x + 20 * len(shown)
    if len(shown) < len(kinds):
        end += stage.text(end + 1, y - 1, f"+{len(kinds) - len(shown)}", 15, colour="soft", at=at + 0.5) + 6
    return end


def _short(finding: Finding) -> str:
    return finding.attribute.removeprefix("gen_ai.")


def _note(stage: Stage, x: float, y: float, findings: list[Finding], limit: float, at: float) -> None:
    """The worst of the findings in handwriting, and how many more there are."""
    first = min(findings, key=lambda f: _ORDER[f.level])
    if first.code == "missing-error-type":
        words = "failed, and nobody knows why"
    elif first.about == "missing":
        words = f"no {_short(first)}"
    else:
        words = _SAID[first.code] + ("" if first.code.startswith(("span-", "status-")) else f": {_short(first)}")
    more = f"  +{len(findings) - 1}" if len(findings) > 1 else ""
    words = fit(words, limit - text_width(more, 23, "hand"), 23, "hand") + more
    stage.note(x, y, words, 23, "red" if first.level == "error" else "goldtext", at, 0)


def _row(stage: Stage, y: float, tally: Tally, findings: list[Finding], at: float) -> None:
    """What one span has to show: in the second column whether it is there, in the third whether it is right."""
    missing, wrong = ([f for f in findings if f.about == about] for about in ("missing", "wrong"))
    asked = [("" if there else "no ") + level for level, group in (("required", tally.required), ("recommended", tally.recommended))
             for there in sorted(group.values(), reverse=True)]
    if tally.type is None:
        stage.text(_THERE, y, "not a GenAI span", 15, colour="soft", at=at)
    elif asked:
        end = _squares(stage, _THERE, y, asked, at)
        if missing:
            _note(stage, _THERE, y + 24, missing, 330, at + 0.5)
        else:
            stage.tick(end + 8, y - 3, 18, "green", at + 0.5)
    values = ["right" if right else "wrong" for right in sorted(tally.values.values())]
    if values:
        end = _squares(stage, _RIGHT, y, values, at + 0.2)
        if wrong:
            _note(stage, _RIGHT, y + 24, wrong, 388, at + 0.7)
        else:
            stage.tick(end + 8, y - 3, 18, "green", at + 0.7)


def _first_step(stage: Stage, y: float, report: Report, at: float) -> None:
    """The finding to begin with, an error before a warning and what is on many spans before the rest, and its repair."""
    found = [finding for finding in report.findings if finding.about != "note"]
    times = Counter((finding.code, finding.attribute) for finding in found)
    if not found:
        return
    first = min(found, key=lambda f: (_ORDER[f.level], -times[f.code, f.attribute]))
    count = times[first.code, first.attribute]
    stage.line((_NAMES, y - 26), (1140, y - 26), "faint", 1.4, at)
    stage.note(_NAMES, y + 12, "start here", 25, "goldtext", at + 0.2, 0)
    stage.text(_THERE, y, first.message + (f", on {count:,} spans" if count > 1 else ""), 15, colour="soft", at=at + 0.2, limit=1140 - _THERE)
    stage.text(_THERE, y + 22, first.fix, 15, at=at + 0.4, limit=1140 - _THERE)
    stage.height = max(stage.height, int(y + 62))


def draw(report: Report, spans: Sequence[Span]) -> Stage:
    """Draw the trace as a tree with two columns. In the first every square is an attribute that the conventions ask
    for, filled when it is there. In the second every square is a recorded value, crossed out when it is wrong. Below
    them stands the repair to begin with."""
    said, marked = verdict(report)
    rows = _tree(spans)
    checked = {id(span): result for span, result in zip(spans, report.checked, strict=True)}
    if len(rows) > 9:
        rank = sorted(rows, key=lambda r: min((_ORDER[f.level] for f in checked[id(r[0])][0]), default=3))[:9]
        rows = [r for r in rows if r in rank]
    height = 66.0
    stage = Stage(1200, int(360 + height * max(3, len(rows))), f"brillQ Signal: {said}",
                  "For every span, the attributes that the conventions ask for, there or missing, and the recorded values, right or wrong.")
    top = stage.heading("Signal", said, marked, f"OpenTelemetry GenAI conventions {report.version}",
                        "good" if not (report.missing or report.wrong) and report.asked else "bad", 1080) + 46
    _gauge(stage, _THERE - 5, top, "Complete?", report.completeness, "gold",
           f"{report.asked - report.missing} of {report.asked} attributes are there")
    _gauge(stage, _RIGHT - 5, top, "Correct?", report.correctness, "red" if report.wrong else "green",
           f"{report.values - report.wrong} of {report.values} values are right")
    y = top + 74
    for x, legend in ((_THERE, (("required",), ("recommended",), ("no required", "no recommended"))), (_RIGHT, (("right",), ("wrong",)))):
        for kinds in legend:
            for kind in kinds:
                _square(stage, x, y, kind, 0.8)
                x += 20
            x += 18 + stage.text(x + 2, y, "missing" if len(kinds) > 1 else kinds[0], 14, colour="soft", at=0.8)
    stage.line((_NAMES, y + 18), (1140, y + 18), "faint", 1.4, 0.8)
    top = y + 50
    places: dict[tuple[str, str], tuple[float, float]] = {}
    for number, (span, depth) in enumerate(rows):
        findings, tally = checked[id(span)]
        y = top + height * number
        x = _NAMES + 30.0 * min(depth, 5)
        at = 1.0 + number * 0.22
        above = places.get((span.trace_id, span.parent_id))
        if above:
            stage.path(f"M{above[0] + 9:.1f} {above[1] + 12:.1f}V{y - 5 if x > above[0] else y - 20:.1f}" + (f"H{x - 6:.1f}" if x > above[0] else ""), "ink", 1.8, at, 0.4)
        places[span.trace_id, span.span_id] = (x, y)
        room = _THERE - 24 - x - (22 if span.error else 0)
        width = stage.text(x, y, span.name or "(no name)", 17, at=at + 0.1, limit=room)
        if span.error:
            stage.cross(x + width + 15, y - 6, 12, "red", at + 0.3)
        if any(f.code == "span-name" for f in findings):
            stage.line((x, y + 6), (x + width, y + 6), "red", 1.8, at + 0.4)
        if any(f.code == "content-captured" for f in findings):
            stage.note(x + 22, y + 25, "message text recorded", 21, "goldtext", at + 0.6, 0)
        _row(stage, y, tally, findings, at + 0.2)
    y = top + height * len(rows)
    if len(rows) < report.spans:
        stage.text(_NAMES, y, f"{len(rows)} of {report.spans:,} spans are shown, those with the worst findings", 15, colour="soft", at=2.4)
        stage.height += 30
        y += 46
    _first_step(stage, y + 16, report, 2.6)
    return stage


def html(report: Report, spans: Sequence[Span]) -> str:
    """The HTML report: the picture, then what is missing and what is wrong, each finding with its span and its repair."""
    facts: list[tuple[str, object]] = [
        ("Completeness", f"{report.completeness:g}/100"), ("Attributes missing", f"{report.missing:,} of {report.asked:,}"),
        ("Correctness", f"{report.correctness:g}/100"), ("Values wrong", f"{report.wrong:,} of {report.values:,}"),
        ("Spans", report.spans), ("GenAI spans", report.genai_spans), ("Errors", len(report.errors)), ("Warnings", len(report.warnings))]
    tones = {"error": "bad", "warning": "warn", "info": "soft"}
    ordered = sorted(report.findings, key=lambda f: (_ORDER[f.level], f.code, f.span))

    def listed(about: str) -> str:
        rows = [[cell(f.level, tones[f.level]), cell(f.code), cell(f.span, "code"), f"{cell(f.message, 'soft')}<br>{cell(f.fix)}"] for f in ordered if f.about == about]
        return grid(["Level", "Finding", "Span", "What is the matter, and what to do"], rows) if rows else "<p>Nothing.</p>"

    kinds = [[cell(name, "code"), cell(count)] for name, count in sorted(report.by_type.items())]
    return page(draw(report, spans), facts, [
        section("What is missing", listed("missing")), section("What is there and wrong", listed("wrong")), section("Notes", listed("note")),
        section("Span types", grid(["Type", "Spans"], kinds) if kinds else "<p>No GenAI spans.</p>")], "brillq-signal")
