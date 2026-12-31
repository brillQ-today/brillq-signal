"""The texts of the package as PyPI needs them, written over the files that the release workflow checked out.

    python .github/scripts/for_pypi.py

PyPI shows the README away from the repository, so its links and pictures get whole addresses that lead to the
released commit. In the README and in the skills a library is installed by its name instead of its address on GitHub.
That holds for the library being released and for those that PyPI already has from us; the others keep the address,
because a name that is still free could be taken by somebody else."""

import functools
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

REPOSITORY, COMMIT = os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_SHA"]
OWNER, LIBRARY = REPOSITORY.split("/")
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")


def whole(target):
    """A path in the repository as an address that works anywhere. Other addresses stay as they are."""
    if re.match(r"(https?://|#|mailto:)", target):
        return target
    if target.lower().endswith(PICTURES):
        return f"https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{target}"
    return f"https://github.com/{REPOSITORY}/{'tree' if Path(target).is_dir() else 'blob'}/{COMMIT}/{target}"


def ask_pypi(address, kind):
    request = urllib.request.Request(address, headers={"Accept": f"application/vnd.pypi.{kind}.v1+json"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


@functools.cache
def on_pypi(name):
    """Whether PyPI has a package of this name whose newest file was built and sent by our repository of the same name."""
    try:
        files = ask_pypi(f"https://pypi.org/simple/{name}/", "simple")["files"]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise
    if not files or not files[-1].get("provenance"):
        return False
    bundles = ask_pypi(files[-1]["provenance"], "integrity")["attestation_bundles"]
    return f"{OWNER}/{name}".lower() in {bundle["publisher"].get("repository", "").lower() for bundle in bundles}


def by_name(text, where):
    """Install commands with names of packages. An address that asks for a certain commit or tag stays."""

    def name(match):
        if match[1] == LIBRARY or on_pypi(match[1]):
            return match[1]
        print(f"{where}: {match[1]} is not on PyPI yet and keeps its address on GitHub")
        return match[0]

    return re.sub(rf"git\+https://github\.com/{OWNER}/(brillq-[a-z]+)(?!\.git|[\w@-])", name, text)


def with_whole_links(text):
    lines, code = [], False
    for line in text.split("\n"):
        if line.lstrip().startswith("```"):
            code = not code
        elif not code:
            line = re.sub(r"\]\(([^)\s]+)\)", lambda match: f"]({whole(match[1])})", line)
            line = re.sub(r'\b(src|srcset|href)="([^"]+)"', lambda match: f'{match[1]}="{whole(match[2])}"', line)
        lines.append(line)
    return "\n".join(lines)


if __name__ == "__main__":
    readme = Path("README.md")
    readme.write_text(with_whole_links(by_name(readme.read_text(encoding="utf-8"), readme)), encoding="utf-8")
    for skill in sorted(Path("skills").rglob("SKILL.md")):
        skill.write_text(by_name(skill.read_text(encoding="utf-8"), skill), encoding="utf-8")
