"""The public page of the test coverage: a badge and a table of every file, from the data of all test runs.

    python .github/scripts/coverage_page.py coverage.json DATA_FOLDER PAGE_FOLDER

``coverage.json`` is the output of ``coverage json``; DATA_FOLDER holds one folder for each test run, named
coverage-data-<system>-<Python version>. The page is published on the ``coverage`` branch."""

import json
import os
import re
import sys
from pathlib import Path

SYSTEMS = {"ubuntu": "Linux", "macos": "macOS", "windows": "Windows"}
STEPS = ((95, "brightgreen"), (90, "green"), (80, "yellowgreen"), (70, "yellow"), (60, "orange"), (0, "red"))


def spans(lines):
    """[3, 4, 5, 9] as [(3, 5), (9, 9)]."""
    out = []
    for line in sorted(set(lines)):
        if out and line == out[-1][1] + 1:
            out[-1] = (out[-1][0], line)
        else:
            out.append((line, line))
    return out


def measured(folder):
    """The systems and Python versions whose results are in the folder, as one phrase."""
    found = {}
    for run in Path(folder).glob("coverage-data-*"):
        system, version = re.fullmatch(r"coverage-data-([a-z]+)-.*?-([\d.]+)", run.name).groups()
        found.setdefault(SYSTEMS.get(system, system), []).append(version)
    phrases = []
    for system, versions in sorted(found.items()):
        versions.sort(key=lambda v: [int(part) for part in v.split(".")])
        phrases.append(f"{system} with Python {versions[0]}" + (f" to {versions[-1]}" if len(versions) > 1 else ""))
    return " · ".join(phrases), sum(map(len, found.values()))


def row(path, data, source):
    """One file: its share, and links to the lines and branches that no test reaches."""
    totals = data["summary"]
    missing = spans([*data["missing_lines"], *(abs(start) for start, _ in data.get("missing_branches", []))])
    links = ", ".join(f"[{a if a == b else f'{a}-{b}'}]({source}/{path}#L{a}{'' if a == b else f'-L{b}'})" for a, b in missing[:12])
    return (f"| [`{path.split('/', 1)[-1]}`]({source}/{path}) | {totals['percent_covered_display']}% "
            f"| {totals['covered_lines']:,} of {totals['num_statements']:,} "
            f"| {totals.get('covered_branches', 0):,} of {totals.get('num_branches', 0):,} | {links}{' …' if len(missing) > 12 else ''} |")


def main(report, folder, page):
    data = json.loads(Path(report).read_text(encoding="utf-8"))
    name = re.search(r'^name = "([^"]+)"', Path("pyproject.toml").read_text(encoding="utf-8"), re.M)[1]
    title = name.replace("brillq-", "brillQ ").title().replace("Brillq", "brillQ")
    server, repository = os.environ.get("GITHUB_SERVER_URL", "https://github.com"), os.environ.get("GITHUB_REPOSITORY", f"brillQ-today/{name}")
    commit, run = os.environ.get("GITHUB_SHA", "main"), os.environ.get("GITHUB_RUN_ID")
    home = f"{server}/{repository}"
    totals = data["totals"]
    share = totals["percent_covered_display"]
    where, runs = measured(folder)
    files = sorted(data["files"].items(), key=lambda item: (item[1]["summary"]["percent_covered"], item[0]))
    text = "\n".join([
        f"# Test coverage of {title}",
        "",
        f"**{share}% of all lines and branches are run by the tests**: {totals['covered_lines']:,} of {totals['num_statements']:,} lines "
        f"and {totals.get('covered_branches', 0):,} of {totals.get('num_branches', 0):,} branches.",
        "",
        f"- Commit: [`{commit[:7]}`]({home}/commit/{commit})",
        f"- Test run: [{f'number {run}' if run else 'on this machine'}]({home}/actions/{f'runs/{run}' if run else ''})",
        f"- {runs} runs counted together: {where}",
        "",
        "| File | Covered | Lines | Branches | Not reached |",
        "|---|--:|--:|--:|---|",
        *(row(path.replace("\\", "/"), entry, f"{home}/blob/{commit}") for path, entry in files if entry["summary"]["num_statements"]),
        "",
        "A branch is each way that a condition or a loop can go. The page is written by the "
        f"[test workflow]({home}/actions/workflows/ci.yml) after every push to `main`. The same measurement on your machine:",
        "",
        "```bash",
        f"git clone {home} && cd {name}",
        "python -m pip install -e . --group test",
        "python -m coverage run -m pytest",
        "python -m coverage combine",
        "python -m coverage report",
        "```",
        "",
    ])
    colour = next(colour for least, colour in STEPS if totals["percent_covered"] >= least)
    out = Path(page)
    out.mkdir(parents=True, exist_ok=True)
    (out / "README.md").write_text(text, encoding="utf-8")
    (out / "badge.json").write_text(json.dumps({"schemaVersion": 1, "label": "coverage", "message": f"{share}%", "color": colour}) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*sys.argv[1:4])
