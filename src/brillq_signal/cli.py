"""Command line interface: ``brillq-signal check trace.json``."""

from __future__ import annotations

import argparse
import glob
import json
import os

from . import __version__
from ._console import echo, report_option, run_cli, save_report
from .lint import lint, load_spans
from .rules import conventions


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
    fmt.add_argument("--json", action="store_true")
    fmt.add_argument("--markdown", action="store_true")
    check.add_argument("--strict", action="store_true", help="also fail on warnings")
    check.add_argument("--min-completeness", type=float, default=0, metavar="SCORE", help="fail when less of what the conventions ask for is there (0 to 100)")
    check.add_argument("--min-correctness", type=float, default=0, metavar="SCORE", help="fail when fewer of the recorded values hold (0 to 100)")
    check.add_argument("--conventions", metavar="FILE", help="check against another version of the conventions, from a file of tools/build_conventions.py")
    check.add_argument("--show-info", action="store_true", help="list info findings too")
    report_option(check)
    shown = sub.add_parser("conventions", help="show the version of the conventions and its span types")
    shown.add_argument("conventions", nargs="?", metavar="FILE", help="another version than the one that comes with the tool")
    return parser


def _expand(paths: list[str]) -> list[str]:
    """The files, with patterns such as traces/*.json filled in: the shells of Windows leave that to the program."""
    out: list[str] = []
    for path in paths:
        matches = sorted(glob.glob(path)) if glob.has_magic(path) and not os.path.exists(path) else []
        out.extend(matches or [path])
    return out


def _main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    conv = conventions(args.conventions)
    if args.command == "conventions":
        echo(f"{conv['source']} {conv['version']}: {len(conv['attributes'])} attributes")
        for name, spec in conv["spans"].items():
            echo(f"  {name} ({spec['kind']}): {', '.join(spec['name_templates'])}")
        return 0
    spans = [span for path in _expand(args.files) for span in load_spans(path)]
    report = lint(spans, conv)
    if args.report:
        from . import visual

        save_report(args.report, visual.draw(report, spans, conv), visual.html(report, spans, conv))
    if args.json:
        echo(json.dumps(report.to_dict(), indent=2))
    elif args.markdown:
        echo(report.to_markdown())
    else:
        counts = {"span": report.spans, "GenAI span": report.genai_spans, "error": len(report.errors), "warning": len(report.warnings)}
        echo(", ".join(f"{count} {name}{'s' * (count != 1)}" for name, count in counts.items()) + f" (conventions {report.version}).")
        for score in report.scores():
            echo(score)
        for name, count in sorted(report.by_type.items()):
            echo(f"  {name}: {count}")
        for finding in report.findings:
            if finding.level != "info" or args.show_info:
                echo(finding)
    failed = bool(report.errors) or (args.strict and bool(report.warnings))
    low = report.completeness < args.min_completeness or report.correctness < args.min_correctness
    return 1 if failed or low else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point: welcome screen without arguments, the demo, and messages instead of tracebacks."""
    from . import demo

    return run_cli(_main, "brillq-signal", argv, intro=demo.intro, demo=demo.run)
