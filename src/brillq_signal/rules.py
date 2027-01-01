"""The conventions as data: the version that comes with the package, or another one from a file."""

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


class Conventions(dict[str, Any]):
    """One version of the OpenTelemetry GenAI semantic conventions, as tools/build_conventions.py writes it: every
    attribute, operation and span type with what it asks for, and the JSON schemas of recorded content."""

    def __init__(self, data: dict[str, Any]) -> None:
        super().__init__(data)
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


@lru_cache(maxsize=1)
def _bundled() -> Conventions:
    return Conventions(json.loads(resources.files("brillq_signal").joinpath("conventions.json").read_text(encoding="utf-8")))


def conventions(path: str | Path | None = None) -> Conventions:
    """The conventions that come with the package, or those of a file made by tools/build_conventions.py. ValueError
    says that the file holds something else."""
    if path is None:
        return _bundled()
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not _bundled().keys() <= data.keys():
        raise ValueError(f"{path} holds no conventions; tools/build_conventions.py makes such files")
    if data["format"] != FORMAT:
        raise ValueError(f"{path} was made for another version of brillQ Signal (format {data['format']}, this one reads {FORMAT})")
    return Conventions(data)
