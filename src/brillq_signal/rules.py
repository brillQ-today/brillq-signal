"""The conventions as data: the versions that come with the package, or another one from a file."""

from __future__ import annotations

import difflib
import json
import re
from collections import Counter
from collections.abc import Callable
from functools import lru_cache
from importlib import resources
from pathlib import Path
from typing import Any

FORMAT = 1  # of the files that tools/build_conventions.py writes


def types_of(kind: str) -> set[str]:
    """The recorded types that fit an attribute of this type. Empty when any of them does."""
    if kind.endswith("[]"):
        return {kind, "array"}
    return {"enum": {"string"}, "double": {"double", "int"}}.get(kind, {kind} if kind in ("string", "int", "boolean") else set())


class Conventions(dict[str, Any]):
    """One version of the OpenTelemetry GenAI semantic conventions, as tools/build_conventions.py writes it: every
    attribute, operation and span type with what it asks for, and the JSON schemas of recorded content."""

    def __init__(self, data: dict[str, Any]) -> None:
        super().__init__(data)
        self.provider = "gen_ai.provider.name" if "gen_ai.provider.name" in self["attributes"] else "gen_ai.system"  # its name up to v1.36.0
        self.intended: Callable[[str], str | None] = lru_cache(maxsize=4096)(self._intended)

    def _intended(self, key: str) -> str | None:
        """The attribute that an unknown name most likely stands for: the same words with a spelling mistake or with a
        word left out, or with a needless "name" at the end. A name with a word more says something else (usage.partial),
        and so does one that differs in a whole word (total_tokens, input_tokens)."""
        registry = self["attributes"]
        words = Counter(re.split(r"[._]", key.lower()))
        for candidate in difflib.get_close_matches(key, list(registry), n=5, cutoff=0.85):
            other = Counter(re.split(r"[._]", candidate))
            left, right = list((words - other).elements()), list((other - words).elements())
            same = len(left) == len(right) and all(
                difflib.SequenceMatcher(None, a, b).ratio() >= 0.7 for a, b in zip(left, right))
            if same or not left or (left == ["name"] and not right):
                replacement = registry[candidate].get("deprecated", {}).get("replacement")
                return str(replacement or candidate)
        return None


def _data(name: str) -> Any:
    return json.loads(resources.files("brillq_signal").joinpath(name).read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def _bundled() -> Conventions:
    return Conventions(_data("conventions.json"))


def _changed(data: Any, changes: Any) -> Any:
    """The data after a JSON Merge Patch (RFC 7396), in which null takes a part away."""
    if not isinstance(changes, dict):
        return changes
    out = dict(data) if isinstance(data, dict) else {}
    for key, value in changes.items():
        if value is None:
            out.pop(key, None)
        else:
            out[key] = _changed(out.get(key), value)
    return out


@lru_cache(maxsize=1)
def versions() -> tuple[Conventions, ...]:
    """The versions that come with the package, the latest first: all releases with conventions for GenAI spans."""
    out, data = [_bundled()], None
    for changes in _data("earlier.json"):  # each one as what differs from the one after it
        data = _changed(data, changes)
        out.append(Conventions(data))
    return tuple(out)


def conventions(version: str | Path | None = None) -> Conventions:
    """The latest release of the conventions that the package has, an earlier one by its number, such as "1.38", or those
    of a file made by tools/build_conventions.py. ValueError says that there are none."""
    if version is None:
        return _bundled()
    if re.fullmatch(r"v?\d+(\.\d+)*", str(version)):
        number = str(version).removeprefix("v")
        found = next((one for one in versions() if f"{one['version']}.".startswith(f"v{number}.")), None)
        if found is None:
            raise ValueError(f"there are no conventions {number} in the package; it has {', '.join(one['version'] for one in versions())}")
        return found
    data = json.loads(Path(version).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not _bundled().keys() <= data.keys():
        raise ValueError(f"{version} holds no conventions; tools/build_conventions.py makes such files")
    if data["format"] != FORMAT:
        raise ValueError(f"{version} was made for another version of brillQ Signal (format {data['format']}, this one reads {FORMAT})")
    return Conventions(data)


@lru_cache(maxsize=256)
def followed(schema_url: str) -> Conventions:
    """The version that an instrumentation says it follows, or the latest release when it names none of the package."""
    return next((one for one in versions() if one["schema_url"] == schema_url), _bundled()) if schema_url else _bundled()
