"""Compares brillQ Signal with OpenTelemetry's own checker on the spans of spans.jsonl.xz.

    python validation/run.py            # measures and writes results.json
    python validation/run.py --check    # exit code 1 when a figure differs from results.json
    python validation/run.py --sample 15    # also shows random problems that only brillQ Signal reports
"""

from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import random
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from checker import CONFORMANCE, CONVENTIONS, WEAVER, Checker, Problems
from documents import Documents

from brillq_signal import lint_span, spans_from_otlp
from brillq_signal.lint import NAMESPACES, Span

HERE = Path(__file__).resolve().parent
KINDS = {"unknown-attribute": "name of an attribute", "deprecated-attribute": "name of an attribute", "wrong-type": "type",
         "enum-case": "value", "custom-value": "value", "unknown-operation": "value", "missing-required": "missing attribute",
         "missing-recommended": "missing attribute", "missing-conditional": "missing attribute", "span-name": "name of the span",
         "span-kind": "kind of the span", "missing-error-type": "error", "missing-error-status": "error", "status-ok": "status",
         "wrong-content": "content"}
OF_THE_SPAN = ("name of the span", "kind of the span", "error", "status")
Unit = tuple[str, str, str, str]  # package, operation, kind of problem, attribute


def halves(packages: Iterable[str]) -> dict[str, list[str]]:
    """Within each project the packages are sorted by the SHA-256 of their name. The first half is for development."""
    projects: dict[str, list[str]] = defaultdict(list)
    for name in sorted(set(packages)):
        projects[name.split("-")[0]].append(name)
    out: dict[str, list[str]] = {"development": [], "published": []}
    for names in projects.values():
        names.sort(key=lambda name: hashlib.sha256(name.encode()).hexdigest())
        middle = (len(names) + 1) // 2
        out["development"] += names[:middle]
        out["published"] += names[middle:]
    return out


def signal(span: Span) -> tuple[Problems, Problems]:
    """What brillQ Signal finds on a span: everything, and the errors and warnings."""
    every: Problems = {}
    serious: Problems = {}
    for finding in lint_span(span)[0]:
        if finding.code in KINDS:
            kind = KINDS[finding.code]
            key = (kind, "" if kind in OF_THE_SPAN else finding.attribute)
            every.setdefault(key, finding.message)
            if finding.level != "info":
                serious.setdefault(key, finding.message)
    return every, serious


def _operation(attributes: dict[str, Any]) -> str:
    names = ("gen_ai.operation.name", "mcp.method.name", "a2a.method.name")
    return next((str(attributes[name]) for name in names if attributes.get(name)), "none")


def compare(rows: list[dict[str, Any]], found: list[Problems], documents: Documents) -> dict[str, Any]:
    known: dict[Unit, list[int]] = defaultdict(lambda: [0, 0])  # spans with the problem, and those where brillQ Signal has it too
    words: dict[Unit, set[str]] = defaultdict(set)
    own: dict[Unit, Counter[str]] = defaultdict(Counter)  # what bears the problem out, by spans
    for row, theirs in zip(rows, found, strict=True):
        [span] = spans_from_otlp({"resourceSpans": [{"scopeSpans": [{"spans": [row]}]}]})
        seen = {"name": span.name, "kind": span.kind, "attributes": span.attributes}
        every, serious = signal(span)
        about = (row["package"], _operation(span.attributes))
        for key in theirs:
            unit = (*about, *key)
            known[unit][0] += row["times"]
            known[unit][1] += row["times"] * (key in every)
            if key not in every:
                words[unit].add(documents.verdict(seen, *key))
        for key in serious:
            own[(*about, *key)]["checker" if key in theirs else documents.verdict(seen, *key)] += row["times"]

    def judged(by: Counter[str]) -> str:
        return next(verdict for verdict in ("no", "open", "yes", "checker") if by[verdict])

    def share(units: list[Unit]) -> dict[str, int]:
        return {"found": sum(known[unit][0] == known[unit][1] for unit in units), "of": len(units)}

    def borne_out(units: list[Unit]) -> dict[str, int]:
        verdicts = Counter(judged(own[unit]) for unit in units)
        return {"by the checker": verdicts["checker"], "by the documents only": verdicts["yes"], "open": verdicts["open"],
                "against the documents": verdicts["no"], "of": len(units)}

    def listed(units: Iterable[Unit], spans: dict[Unit, int]) -> list[dict[str, Any]]:
        return [dict(zip(("package", "operation", "kind", "attribute"), unit, strict=True)) | {"spans": spans[unit]} for unit in sorted(units)]

    missed = {unit: spans - both for unit, (spans, both) in known.items() if spans != both}
    undecided = {unit: by["no"] + by["open"] for unit, by in own.items() if judged(by) in ("no", "open")}
    packages = sorted({row["package"] for row in rows})
    return {
        "packages": packages,
        "spans": sum(row["times"] for row in rows), "different spans": len(rows),
        "problems of the checker": {
            "all": share(list(known)),
            "by kind": {kind: share([unit for unit in known if unit[2] == kind]) for kind in sorted({unit[2] for unit in known})},
            "by package": {name: share([unit for unit in known if unit[0] == name]) for name in packages},
            "not found": [{**entry, "the documents bear it out": " and ".join(sorted(words[unit]))}
                          for unit, entry in zip(sorted(missed), listed(missed, missed), strict=True)]},
        "problems of brillQ Signal": {
            "all": borne_out(list(own)),
            "by kind": {kind: borne_out([unit for unit in own if unit[2] == kind]) for kind in sorted({unit[2] for unit in own})},
            "not decided": listed(undecided, undecided)},
    }


def show(name: str, figures: dict[str, Any]) -> None:
    known, own = figures["problems of the checker"], figures["problems of brillQ Signal"]
    print(f"\n{name} half: {len(figures['packages'])} packages, {figures['spans']:,} spans")
    print(f"  {'kind of problem':22}{'found, of the checker':>23}   {'reported: by the checker, by the documents, open, against':>58}")
    for kind in [*sorted(set(known["by kind"]) | set(own["by kind"])), "all"]:
        theirs = known["all"] if kind == "all" else known["by kind"].get(kind, {"found": 0, "of": 0})
        ours = own["all"] if kind == "all" else own["by kind"].get(kind, dict.fromkeys(own["all"], 0))
        print(f"  {kind:22}{theirs['found']:>14} of {theirs['of']:>5}   {ours['of']:>12}: {ours['by the checker']:>5}, "
              f"{ours['by the documents only']:>5}, {ours['open']:>5}, {ours['against the documents']:>5}")
    whole = sum(share["found"] == share["of"] for share in known["by package"].values())
    print(f"  everything found in {whole} of {len(figures['packages'])} packages")
    for entry in known["not found"]:
        print(f"  not found: {entry['package']}, {entry['operation']}, {entry['kind']} {entry['attribute']} ({entry['spans']} spans; "
              f"the documents bear it out: {entry['the documents bear it out']})")


def sample(rows: list[dict[str, Any]], found: list[Problems], documents: Documents, number: int) -> None:
    cases = {}
    for row, theirs in zip(rows, found, strict=True):
        [span] = spans_from_otlp({"resourceSpans": [{"scopeSpans": [{"spans": [row]}]}]})
        seen = {"name": span.name, "kind": span.kind, "attributes": span.attributes}
        for key, message in signal(span)[1].items():
            if key not in theirs:
                cases.setdefault((row["package"], _operation(span.attributes), *key), (row["test"], seen, message, documents.verdict(seen, *key)))
    for unit in random.Random(2026).sample(sorted(cases), number):
        test, seen, message, verdict = cases[unit]
        short = {key: str(value)[:60] for key, value in seen["attributes"].items()}
        print(f"\n{unit[0]}: {test}\n  {seen['name']!r}, {seen['kind']}, {short}\n  {message}\n  the documents bear it out: {verdict}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with results.json and write nothing")
    parser.add_argument("--sample", type=int, default=0, metavar="N", help="show N random problems that only brillQ Signal reports")
    parser.add_argument("--spans", type=Path, help="measure another recording by record.py and only show the figures")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="where the downloads are kept")
    args = parser.parse_args()
    checker = Checker(args.cache)
    documents = Documents(checker.documents)
    with lzma.open(args.spans or HERE / "spans.jsonl.xz", "rt", encoding="utf-8") as file:
        rows = [json.loads(line) for line in file]
    start = time.perf_counter()
    found = checker.problems(rows, NAMESPACES)
    theirs = time.perf_counter() - start
    start = time.perf_counter()
    for row in rows:
        lint_span(spans_from_otlp({"resourceSpans": [{"scopeSpans": [{"spans": [row]}]}]})[0])
    print(f"{len(rows):,} different spans: the checker took {theirs:.0f} s, brillQ Signal {time.perf_counter() - start:.1f} s")
    figures: dict[str, Any] = {}
    for name, packages in halves(row["package"] for row in rows).items():
        chosen = [index for index, row in enumerate(rows) if row["package"] in packages]
        half = [rows[index] for index in chosen], [found[index] for index in chosen]
        figures[name] = compare(*half, documents)
        show(name, figures[name])
        if args.sample and name == "published":
            sample(*half, documents, args.sample)
    results = {"versions": {"weaver": WEAVER, "semantic-conventions-genai": CONVENTIONS, "semantic-conventions-conformance": CONFORMANCE},
               "figures": figures}
    if args.spans:
        return 0
    file_with_results = HERE / "results.json"
    if args.check:
        same = json.loads(file_with_results.read_text(encoding="utf-8")) == results
        print("\nevery figure is the same as in results.json" if same else "\nthe figures differ from results.json")
        return 0 if same else 1
    file_with_results.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
