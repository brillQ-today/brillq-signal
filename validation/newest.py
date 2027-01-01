"""Tries brillQ Signal with the conventions as they stand today: the last release, and what is being prepared after it.

    python validation/newest.py FOLDER    # writes a page and the data of both versions; exit code 1 when somebody has to look

GitHub runs this every week and puts the folder on the branch `conventions`. Somebody has to look when there is a release
that the package does not carry, when tools/build_conventions.py cannot read a part of a version, or when brillQ Signal
and OpenTelemetry's own checker agree on less than 95% of the problems.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from brillq_signal import Conventions, conventions

PROJECT = "https://github.com/open-telemetry/semantic-conventions-genai"
OURS = "https://github.com/brillQ-today/brillq-signal"
LEAST = 95
NOTHING = "not asked for"
LEVELS = {"conditionally_required": "required under a condition", "opt_in": NOTHING}  # an opt-in attribute waits for the wish of a user
Difference = tuple[str, str, str]  # what it is about, and what the one and the other version say


def newest() -> tuple[str, str, str]:
    """The last release, its commit, and the commit of what is being prepared after it."""
    lines = subprocess.run(["git", "ls-remote", PROJECT, "refs/tags/v*", "refs/heads/main"], check=True, capture_output=True, text=True).stdout
    commits = {name: commit for commit, name in re.findall(r"^(\w+)\trefs/(?:tags|heads)/(\S+)$", lines, re.M)}
    releases = [name for name in commits if re.fullmatch(r"v\d+\.\d+\.\d+", name)]
    last = max(releases, key=lambda name: [int(part) for part in name[1:].split(".")])
    return last, commits.get(f"{last}^{{}}", commits[last]), commits["main"]  # a tag with a message of its own points to the commit


def _level(rule: dict[str, Any] | None) -> str:
    if rule is None:
        return NOTHING
    level = str(rule["level"])
    return LEVELS.get(level, f"{level} under a condition" if rule["condition"] else level)


def _kind(span: dict[str, Any]) -> str:
    return str(span.get("kind", "")) + (", or internal in the same process" if span.get("same_process") else "")


def _attributes(before: Conventions, after: Conventions) -> list[Difference]:
    out = []
    for key, meta in sorted(after["attributes"].items()):
        known = before["attributes"].get(key)
        members = [f"`{member}`" for member in meta.get("members", ()) if member not in (known or {}).get("members", ())]
        if "deprecated" in meta:
            if known and "deprecated" not in known:
                instead = meta["deprecated"].get("replacement")
                out.append((f"`{key}`", "an attribute", "outdated" + (f", `{instead}` takes its place" if instead else "")))
        elif known is None:
            out.append((f"`{key}`", "unknown", f"an attribute, {meta['type']}"))
        elif meta["type"] != known["type"]:
            out.append((f"`{key}`", known["type"], meta["type"]))
        elif members:
            number = len(known.get("members", ()))
            out.append((f"`{key}`", f"{number} value{'s' * (number != 1)}", f"also {', '.join(members)}"))
    return out


def differences(before: Conventions, after: Conventions) -> list[Difference]:
    """What two versions ask of a span: its attributes, its kind, and what has to be there."""
    out = _attributes(before, after)
    for part in ("spans", "refinements"):
        for name in sorted(before[part].keys() | after[part].keys()):
            one, other = before[part].get(name), after[part].get(name)
            if one is None or other is None:
                known = ("unknown", "a type of span")
                out.append((f"`{name}` spans", known[one is not None], known[other is not None]))
                continue
            if _kind(one) != _kind(other):
                out.append((f"kind of `{name}` spans", _kind(one), _kind(other)))
            for key in sorted(one["attributes"].keys() | other["attributes"].keys()):
                level, instead = _level(one["attributes"].get(key)), _level(other["attributes"].get(key))
                if level != instead and "deprecated" not in after["attributes"].get(key, {}):
                    out.append((f"`{key}` on `{name}` spans", level, instead))
    return out


def share(part: int, whole: int) -> float:
    return 100 * part / whole if whole else 100.0


def totals(results: dict[str, Any]) -> tuple[tuple[int, int], tuple[int, int]]:
    """Over all packages: the problems of the checker that are found, and the problems reported that hold."""
    halves = results["figures"].values()
    known = [half["problems of the checker"]["all"] for half in halves]
    own = [half["problems of brillQ Signal"]["all"] for half in halves]
    return ((sum(each["found"] for each in known), sum(each["of"] for each in known)),
            (sum(each["by the checker"] + each["by the documents only"] for each in own), sum(each["of"] for each in own)))


def to_look_at(release: str, measured: dict[str, dict[str, Any]], carried: str) -> list[str]:
    """Why somebody has to look, nothing when all is well."""
    out = [] if release == carried else [f"{release} is released, and the package carries {carried}"]
    for results in measured.values():
        name = results["conventions"]
        out += [f"{name}: {point}" for point in results["not read"]]
        for (part, whole), what in zip(totals(results), ("problems of OpenTelemetry's checker are found", "reported problems hold"), strict=True):
            if share(part, whole) < LEAST:
                out.append(f"{name}: only {part:,} of {whole:,} {what}")
    return out


def page(measured: dict[str, dict[str, Any]], attention: list[str], changes: list[Difference], carried: str) -> str:
    """The page in Markdown."""
    halves = next(iter(measured.values()))["figures"].values()
    spans, packages = sum(half["spans"] for half in halves), sum(len(half["packages"]) for half in halves)
    rows = []
    for file, results in measured.items():
        found, hold = totals(results)
        rows.append(f"| [{results['conventions']}]({PROJECT}/tree/{results['versions']['semantic-conventions-genai']}), {results['date']} "
                    f"| {found[0]:,} of {found[1]:,}, {share(*found):.1f}% | {hold[0]:,} of {hold[1]:,}, {share(*hold):.1f}% | [`{file}`]({file}) |")
    file, coming = next(reversed(measured.items()))
    return "\n".join([
        "# The conventions as they stand today", "",
        "The OpenTelemetry semantic conventions for GenAI are still in development. Every week brillQ Signal reads the last release and what is "
        f"being prepared after it, and checks {spans:,} spans of {packages} instrumentations by both, side by side with OpenTelemetry's own checker.", "",
        *(["**Somebody has to look:**", "", *(f"- {point}" for point in attention)] if attention else
          [f"**All is well.** The package carries the last release, {carried}, and both versions are read completely."]), "",
        "| Conventions | Problems of the checker that brillQ Signal finds | Problems of brillQ Signal that hold | Data |", "|---|---:|---:|---|", *rows, "",
        f"How this is measured: [validation/README.md]({OURS}/blob/main/validation/README.md). There the figures are those of one half of the "
        "packages, here those of all.", "",
        f"## Check your traces by {coming['conventions']}", "", "```bash",
        f"curl -LO https://raw.githubusercontent.com/brillQ-today/brillq-signal/conventions/{file}",
        f"brillq-signal check traces/*.json --conventions {file}", "```", "",
        f"## What {carried} and {coming['conventions']} ask of a span", "",
        *([f"| | {carried} | {coming['conventions']} |", "|---|---|---|", *(f"| {' | '.join(change)} |" for change in changes)] if changes else ["The same."]), ""])


def main() -> int:
    # Here and not above, because it needs the packages of requirements.txt and the functions above do not.
    from run import HERE, Measurement, recording

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path, help="where the page and the data are written")
    parser.add_argument("--cache", type=Path, default=HERE / ".cache", help="where the downloads are kept")
    args = parser.parse_args()
    rows, carried = recording(), conventions()
    release, *commits = newest()
    with ThreadPoolExecutor() as pool:
        measured = list(pool.map(lambda commit: Measurement(rows, commit, args.cache), commits))
    args.folder.mkdir(parents=True, exist_ok=True)
    results = {}
    for file, measurement in zip(("release.json", "coming.json"), measured, strict=True):
        (args.folder / file).write_text(json.dumps(measurement.rules, indent=1) + "\n", encoding="utf-8", newline="\n")
        results[file] = measurement.results()
    attention = to_look_at(release, results, carried["version"])
    text = page(results, attention, differences(carried, measured[-1].rules), carried["version"])
    (args.folder / "README.md").write_text(text, encoding="utf-8", newline="\n")
    print(text)
    return 1 if attention else 0


if __name__ == "__main__":
    sys.exit(main())
