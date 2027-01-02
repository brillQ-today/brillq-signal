"""Command line interface: ``brillq-signal check trace.json``."""

from __future__ import annotations

import argparse
import glob
import json
import os

from . import __version__
from ._console import echo, report_option, run_cli, save_report
from .files import load_spans
from .lint import Report, lint
from .rules import Conventions, conventions, versions
from .spans import Finding, printable


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="brillq-signal",
        description="Check AI agent telemetry (OTLP JSON) against the OpenTelemetry GenAI semantic conventions.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)
    report_option(sub.add_parser("demo", help="a short tour on built-in sample data, no setup needed"))
    check = sub.add_parser("check", help="check one or more OTLP JSON exports")
    check.add_argument("files", nargs="+", help="OTLP JSON files (or JSON Lines of export requests)")
    fmt = check.add_mutually_exclusive_group()
    fmt.add_argument("--json", action="store_true", help="print JSON")
    fmt.add_argument("--markdown", action="store_true", help="print Markdown, for a pull request or an issue")
    check.add_argument("--strict", action="store_true", help="also fail on warnings")
    check.add_argument("--min-completeness", type=float, default=0, metavar="SCORE", help="fail when less of what the conventions ask for is there (0 to 100)")
    check.add_argument("--min-correctness", type=float, default=0, metavar="SCORE", help="fail when fewer of the recorded values hold (0 to 100)")
    check.add_argument("--conventions", metavar="VERSION", action="append",
                       help="check against this version of the conventions, such as 1.38, or a file of tools/build_conventions.py, and not against the "
                       "one that the spans name; give it again to see what has to change for another version")
    check.add_argument("--show-info", action="store_true", help="list info findings too")
    report_option(check)
    shown = sub.add_parser("conventions", help="show the span types of a version of the conventions, and the versions in the package")
    shown.add_argument("conventions", nargs="?", metavar="VERSION", help="another version than the latest one in the package, or a file")
    return parser


def _expand(paths: list[str]) -> list[str]:
    """The files, with patterns such as traces/*.json filled in: the shells of Windows leave that to the program."""
    out: list[str] = []
    for path in paths:
        matches = sorted(glob.glob(path)) if glob.has_magic(path) and not os.path.exists(path) else []
        out.extend(matches or [path])
    return out


def _steps(report: Report, other: Report) -> str:
    """Both scores by another version, and what has to change before the spans are right by it too."""
    things: dict[tuple[str, str], list[Finding]] = {}
    found = other.beyond(report)
    repairs = {finding.fix for finding in found}
    for finding in found:
        if finding.fix.partition(" holds it: ")[2] not in repairs:  # an outdated name and the missing one are one thing to change
            things.setdefault((finding.code, finding.attribute), []).append(finding)
    count = f"{len(things)} thing{'s' * (len(things) != 1)} to change:" if things else "nothing else to change."
    return "\n".join([f"By {other.version}: completeness {other.completeness:g}/100, correctness {other.correctness:g}/100, {count}",
                      *(printable(f"- {found[0].message} ({len(found)} span{'s' * (len(found) != 1)}): {found[0].fix}") for found in things.values())])


def _main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "conventions":
        conv = conventions(args.conventions)
        echo(f"{conv['source']} {conv['version']}: {len(conv['attributes'])} attributes")
        for name, spec in conv["spans"].items():
            echo(f"  {name} ({spec['kind']}): {', '.join(spec['name_templates'])}")
        echo(f"In the package: {', '.join(one['version'] for one in versions())}")
        return 0
    against: list[Conventions | None] = [conventions(version) for version in args.conventions or ()]
    spans = [span for path in _expand(args.files) for span in load_spans(path)]
    report, *further = [lint(spans, conv) for conv in against or [None]]
    if args.report:
        from . import visual

        save_report(args.report, visual.draw(report, spans), visual.html(report, spans))
    if args.json:
        others = [{**other.to_dict(), "findings": [finding.to_dict() for finding in other.beyond(report)]} for other in further]
        echo(json.dumps({**report.to_dict(), **({"further": others} if others else {})}, indent=2))
    else:
        echo("\n\n".join([report.to_markdown() if args.markdown else report.to_text(args.show_info), *(_steps(report, other) for other in further)]))
    failed = bool(report.errors) or (args.strict and bool(report.warnings))
    low = report.completeness < args.min_completeness or report.correctness < args.min_correctness
    return 1 if failed or low else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point: welcome screen without arguments, the demo, and messages instead of tracebacks."""
    from . import demo

    return run_cli(_main, "brillq-signal", argv, intro=demo.intro, demo=demo.run)
