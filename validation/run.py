"""Compares brillQ Signal with OpenTelemetry's own checker on the spans of spans.jsonl.xz, for two versions of the
conventions: the release that the package carries and a state of the coming version. Then its reader of OTLP JSON decides
the cases that protobuf has for its own parsers (wire.py).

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
import runpy
import sys
import time
from collections import Counter, defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import wire
from checker import COMING, RELEASE, Checker, Problems, download
from documents import Documents

from brillq_signal import Conventions, conventions, lint_span, spans_from_otlp
from brillq_signal.lint import NAMESPACES, Span

HERE = Path(__file__).resolve().parent
KINDS = {"unknown-attribute": "name of an attribute", "deprecated-attribute": "name of an attribute", "wrong-type": "type",
         "enum-case": "value", "outdated-value": "value", "custom-value": "value", "unknown-operation": "value",
         "out-of-range": "meaning", "contradiction": "meaning", "wrong-value": "meaning", "not-wanted": "meaning", "missing-required": "missing attribute",
         "missing-recommended": "missing attribute", "missing-conditional": "missing attribute", "missing-error-type": "missing attribute",
         "span-name": "name of the span", "span-kind": "kind of the span", "status-not-error": "status of the span",
         "status-ok": "status of the span", "wrong-content": "content"}
OF_THE_SPAN = ("name of the span", "kind of the span", "status of the span")
Unit = tuple[str, str, str, str]  # package, operation, kind of problem, attribute
Row = dict[str, Any]


def recording(file: Path = HERE / "spans.jsonl.xz") -> list[Row]:
    with lzma.open(file, "rt", encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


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


def read(row: Row) -> Span:
    """The recording has neither ids nor times. A span without a duration says that it is not known."""
    whole = {**row, "traceId": "1" * 32, "spanId": "1" * 16, "startTimeUnixNano": "1767225600000000000", "endTimeUnixNano": "1767225600000000000"}
    [span] = spans_from_otlp({"resourceSpans": [{"scopeSpans": [{"spans": [whole]}]}]})
    return span


def signal(span: Span, rules: Conventions) -> tuple[Problems, Problems]:
    """What brillQ Signal finds on a span: everything, and the errors and warnings."""
    every: Problems = {}
    serious: Problems = {}
    for finding in lint_span(span, rules)[0]:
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


def compare(rows: list[Row], found: list[Problems], documents: Documents, rules: Conventions) -> dict[str, Any]:
    known: dict[Unit, list[int]] = defaultdict(lambda: [0, 0])  # spans with the problem, and those where brillQ Signal has it too
    words: dict[Unit, set[str]] = defaultdict(set)
    own: dict[Unit, Counter[str]] = defaultdict(Counter)  # what bears the problem out, by spans
    for row, theirs in zip(rows, found, strict=True):
        span = read(row)
        seen: dict[str, Any] = {"name": span.name, "kind": span.kind, "attributes": span.attributes}
        every, serious = signal(span, rules)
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

    def once(units: Iterable[Unit]) -> dict[tuple[str, str], list[Unit]]:
        """The same problem in several packages or operations is one kind of problem: the kind and the attribute."""
        out: dict[tuple[str, str], list[Unit]] = defaultdict(list)
        for unit in units:
            out[unit[2:]].append(unit)
        return out

    def share(units: list[Unit]) -> dict[str, int]:
        found = {unit for unit in units if known[unit][0] == known[unit][1]}
        kinds = once(units)
        return {"found": len(found), "of": len(units), "kinds found": sum(found.issuperset(same) for same in kinds.values()), "kinds": len(kinds)}

    def verdicts(each: list[str]) -> dict[str, int]:
        by = Counter(each)
        return {"by the checker": by["checker"], "by the documents only": by["yes"], "open": by["open"], "against the documents": by["no"], "of": len(each)}

    def borne_out(units: list[Unit]) -> dict[str, Any]:
        # A kind of problem that the checker reports in one package is not one that only the documents bear out.
        kinds = [{judged(own[unit]) for unit in same} for same in once(units).values()]
        return {**verdicts([judged(own[unit]) for unit in units]),
                "kinds": verdicts([next(verdict for verdict in ("no", "checker", "open", "yes") if verdict in by) for by in kinds])}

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
            "by the documents only": [{"kind": kind, "attribute": attribute, "problems": len(same), "operations": sorted({unit[1] for unit in same}),
                                       "the checker reports it elsewhere": any(own[unit]["checker"] for unit in once(own)[kind, attribute])}
                                      for (kind, attribute), same in sorted(once(unit for unit in own if judged(own[unit]) == "yes").items())],
            "not decided": listed(undecided, undecided)},
    }


def complete(rows: list[Row], rules: Conventions) -> dict[str, int]:
    """Spans on which everything is there that the conventions ask for, and those of them that hold a wrong value."""
    out = {"spans": 0, "complete": 0, "complete and wrong": 0}
    for row in rows:
        tally = lint_span(read(row), rules)[1]
        asked = {**tally.required, **tally.recommended}
        if asked:
            whole = all(asked.values())
            out["spans"] += row["times"]
            out["complete"] += row["times"] * whole
            out["complete and wrong"] += row["times"] * (whole and not all(tally.values.values()))
    return out


class Measurement:
    """What the checker and brillQ Signal find on the recorded spans by the conventions at one commit."""

    def __init__(self, rows: list[Row], commit: str, cache: Path) -> None:
        self.rows = rows
        checker = Checker(commit, cache)
        build = runpy.run_path(str(HERE.parent / "tools" / "build_conventions.py"))["build"]
        data, self.unread = build(checker.conventions, commit, checker.date)
        self.rules = Conventions(data)
        self.documents = Documents(checker.conventions / "docs")
        start = time.perf_counter()
        self.found = checker.problems(rows, NAMESPACES)
        self.seconds = time.perf_counter() - start
        self.unread += [f"the checker has a finding that is not compared: {name}" for name in sorted(checker.unknown)]
        self.versions = checker.versions

    def half(self, packages: list[str]) -> tuple[list[Row], list[Problems]]:
        chosen = [index for index, row in enumerate(self.rows) if row["package"] in packages]
        return [self.rows[index] for index in chosen], [self.found[index] for index in chosen]

    def results(self) -> dict[str, Any]:
        figures: dict[str, Any] = {}
        for name, packages in halves(row["package"] for row in self.rows).items():
            rows, found = self.half(packages)
            figures[name] = {**compare(rows, found, self.documents, self.rules), "complete spans": complete(rows, self.rules)}
        return {"conventions": self.rules["version"], "date": self.rules["date"], "versions": self.versions, "not read": self.unread, "figures": figures}


def format_tests(cache: Path) -> dict[str, Any]:
    file = cache / f"protobuf-{wire.COMMIT[:12]}.cc"
    if not file.exists():
        file.write_bytes(download(wire.SUITE))
    return wire.measure(file.read_text(encoding="utf-8"))


def show(name: str, figures: dict[str, Any]) -> None:
    known, own = figures["problems of the checker"], figures["problems of brillQ Signal"]
    print(f"\n{name} half: {len(figures['packages'])} packages, {figures['spans']:,} spans")
    print(f"  {'kind of problem':22}{'found, of the checker':>23}   {'reported: by the checker, by the documents, open, against':>58}")
    for kind in [*sorted(set(known["by kind"]) | set(own["by kind"])), "all"]:
        theirs = known["all"] if kind == "all" else known["by kind"].get(kind, {"found": 0, "of": 0})
        ours = own["all"] if kind == "all" else own["by kind"].get(kind, dict.fromkeys(own["all"], 0))
        print(f"  {kind:22}{theirs['found']:>14} of {theirs['of']:>5}   {ours['of']:>12}: {ours['by the checker']:>5}, "
              f"{ours['by the documents only']:>5}, {ours['open']:>5}, {ours['against the documents']:>5}")
    theirs, ours = known["all"], own["all"]["kinds"]
    print(f"  each kind and attribute counted once: {theirs['kinds found']} of {theirs['kinds']} found everywhere; {ours['of']} reported: {ours['by the checker']} by the checker, "
          f"{ours['by the documents only']} by the documents only, {ours['open']} open, {ours['against the documents']} against")
    for entry in own["by the documents only"]:
        print(f"    by the documents: {entry['problems']:>3} x {entry['kind']} {entry['attribute']} ({', '.join(entry['operations'])})"
              + ("; the checker reports it elsewhere" if entry["the checker reports it elsewhere"] else ""))
    whole = sum(share["found"] == share["of"] for share in known["by package"].values())
    print(f"  everything found in {whole} of {len(figures['packages'])} packages")
    for entry in known["not found"]:
        print(f"  not found: {entry['package']}, {entry['operation']}, {entry['kind']} {entry['attribute']} ({entry['spans']} spans; "
              f"the documents bear it out: {entry['the documents bear it out']})")
    spans = figures["complete spans"]
    print(f"  {spans['complete']:,} of {spans['spans']:,} GenAI spans are complete, {spans['complete and wrong']:,} of them hold a wrong value")


def sample(rows: list[Row], found: list[Problems], documents: Documents, rules: Conventions, number: int) -> None:
    cases: dict[Unit, tuple[str, dict[str, Any], str, str]] = {}
    for row, theirs in zip(rows, found, strict=True):
        span = read(row)
        seen: dict[str, Any] = {"name": span.name, "kind": span.kind, "attributes": span.attributes}
        for key, message in signal(span, rules)[1].items():
            if key not in theirs:
                cases.setdefault((row["package"], _operation(span.attributes), *key), (row["test"], seen, message, documents.verdict(seen, *key)))
    for unit in random.Random(2026).sample(sorted(cases), min(number, len(cases))):
        test, seen, message, verdict = cases[unit]
        short = {key: str(value)[:60] for key, value in seen["attributes"].items()}
        print(f"\n{unit[0]}: {test}\n  {seen['name']!r}, {seen['kind']}, {short}\n  {message}\n  the documents bear it out: {verdict}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--check", action="store_true", help="compare with results.json and write nothing")
    parser.add_argument("--sample", type=int, default=0, metavar="N", help="show N random problems that only brillQ Signal reports")
    parser.add_argument("--spans", type=Path, default=HERE / "spans.jsonl.xz", help="measure another recording by record.py and only show the figures")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="where the downloads are kept")
    args = parser.parse_args()
    rows = recording(args.spans)
    with ThreadPoolExecutor() as pool:  # the checkers are programs of their own, so they run side by side
        release, coming = pool.map(lambda commit: Measurement(rows, commit, args.cache), (RELEASE, COMING))
    if release.rules != conventions():
        raise SystemExit("the package carries other conventions than tools/build_conventions.py makes from the release")
    start = time.perf_counter()
    for row in rows:
        lint_span(read(row))
    print(f"{len(rows):,} different spans: the checker took {release.seconds:.0f} s, brillQ Signal {time.perf_counter() - start:.1f} s")
    results = {}
    for name, measured in (("release", release), ("coming", coming)):
        results[name] = measured.results()
        print(f"\nConventions {results[name]['conventions']} of {results[name]['date']}" + "".join(f"\n  not read: {point}" for point in measured.unread))
        for half, figures in results[name]["figures"].items():
            show(half, figures)
        if args.sample:
            sample(*measured.half(results[name]["figures"]["published"]["packages"]), measured.documents, measured.rules, args.sample)
    if args.spans != HERE / "spans.jsonl.xz":
        return 0
    results["format"] = tests = format_tests(args.cache)
    print(f"\nOTLP JSON: of {tests['cases']} cases that protobuf has for its own parsers, "
          + " and ".join(f"{who} decides {count}" for who, count in tests["decided rightly"].items()) + " as they ask")
    file_with_results = HERE / "results.json"
    if args.check:
        same = json.loads(file_with_results.read_text(encoding="utf-8")) == results
        print("\nevery figure is the same as in results.json" if same else "\nthe figures differ from results.json")
        return 0 if same else 1
    file_with_results.write_text(json.dumps(results, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
