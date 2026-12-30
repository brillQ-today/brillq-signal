"""Command line interface: ``brillq-signal check trace.json``."""

from __future__ import annotations

import argparse
import glob
import json
import os
import sys

from . import __version__
from ._console import echo, report_option, run_cli, save_report
from .lint import conventions, lint, load_spans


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
    check.add_argument("--min-coverage", type=float, default=0, help="fail below this coverage score")
    check.add_argument("--show-info", action="store_true", help="list info findings too")
    report_option(check)
    sub.add_parser("conventions", help="show the bundled conventions version and span types")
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
    if args.command == "conventions":
        conv = conventions()
        echo(f"{conv['source']} {conv['version']}: {len(conv['attributes'])} attributes")
        for name, spec in conv["spans"].items():
            echo(f"  {name} ({spec['kind']}): {', '.join(spec['name_templates'])}")
        return 0
    spans = []
    try:
        for path in _expand(args.files):
            spans.extend(load_spans(path))
    except (OSError, ValueError) as error:
        echo(f"brillq-signal: {error}", file=sys.stderr)
        return 2
    report = lint(spans)
    if args.report:
        from . import visual

        save_report(args.report, visual.draw(report, spans), visual.html(report, spans))
    if args.json:
        echo(json.dumps(report.to_dict(), indent=2))
    elif args.markdown:
        echo(report.to_markdown())
    else:
        summary = report.summary()
        echo(f"{summary['spans']} spans, {summary['genai_spans']} GenAI spans, coverage {report.coverage:g}/100, "
              f"{summary['errors']} errors, {summary['warnings']} warnings (conventions {conventions()['version']}).")
        for name, count in sorted(report.by_type.items()):
            echo(f"  {name}: {count}")
        for finding in report.findings:
            if finding.level != "info" or args.show_info:
                echo(finding)
    failed = bool(report.errors) or (args.strict and bool(report.warnings)) or report.coverage < args.min_coverage
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    """Entry point: welcome screen without arguments, the demo, and messages instead of tracebacks."""
    from . import demo

    return run_cli(_main, "brillq-signal", argv, intro=demo.intro, demo=demo.run)


if __name__ == "__main__":
    raise SystemExit(main())
