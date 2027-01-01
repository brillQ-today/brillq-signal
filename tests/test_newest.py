"""The weekly look at the conventions of today: which versions it takes, when it asks for help, and what its page says."""

import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

from brillq_signal import Conventions, conventions

SCRIPT = Path(__file__).resolve().parent.parent / "validation" / "newest.py"
if not SCRIPT.exists():
    pytest.skip("the source archive has no measurement", allow_module_level=True)
WEEKLY = runpy.run_path(str(SCRIPT))


def rule(level="recommended", condition=""):
    return {"level": level, "condition": condition}


def version(attributes, **parts):
    return Conventions({"version": "v0.1.0", "attributes": attributes, "spans": {}, "refinements": {}, **parts})


def results(name="v0.1.0", found=99, of=100, hold=99, not_read=()):
    half = {"packages": ["a", "b"], "spans": 1200, "problems of the checker": {"all": {"found": found, "of": of}},
            "problems of brillQ Signal": {"all": {"by the checker": hold - 9, "by the documents only": 9, "open": 100 - hold, "against the documents": 0, "of": 100}}}
    return {"conventions": name, "date": "2026-12-29", "versions": {"semantic-conventions-genai": "c0ffee"}, "not read": list(not_read),
            "figures": {"development": half, "published": half}}


def test_the_newest_release_is_the_highest_number(monkeypatch):
    lines = ["aaa\trefs/heads/main", "bbb\trefs/tags/v0.9.0", "ccc\trefs/tags/v0.10.0", "ddd\trefs/tags/v0.10.0^{}", "eee\trefs/tags/v0.11.0-rc.1"]
    monkeypatch.setattr(WEEKLY["subprocess"], "run", lambda *_, **__: SimpleNamespace(stdout="\n".join(lines) + "\n"))
    assert WEEKLY["newest"]() == ("v0.10.0", "ddd", "aaa")  # the commit, not the tag that points to it
    del lines[3]
    assert WEEKLY["newest"]() == ("v0.10.0", "ccc", "aaa")


def test_differences_between_two_versions():
    attributes = {"gen_ai.a": {"type": "string", "members": ["x"]}, "gen_ai.b": {"type": "int"}, "gen_ai.c": {"type": "string"},
                  "gen_ai.d": {"type": "string"}, "gen_ai.old": {"type": "string", "deprecated": {"replacement": "gen_ai.c"}}}
    before = version(attributes, spans={
        "chat": {"kind": "client", "same_process": True, "attributes": {"gen_ai.a": rule("required"), "gen_ai.c": rule(), "gen_ai.d": rule("opt_in")}},
        "gone": {"kind": "client", "attributes": {}}})
    after = version({
        "gen_ai.a": {"type": "string", "members": ["x", "y"]}, "gen_ai.b": {"type": "double"},
        "gen_ai.c": {"type": "string", "deprecated": {"replacement": "gen_ai.e"}}, "gen_ai.d": {"type": "string", "deprecated": {"replacement": None}},
        "gen_ai.e": {"type": "string[]"}, "gen_ai.old": attributes["gen_ai.old"],
        "gen_ai.older": {"type": "string", "deprecated": {"replacement": None}}},
        spans={"chat": {"kind": "client", "attributes": {"gen_ai.a": rule("conditionally_required", "If set."), "gen_ai.b": rule("recommended", "If set."),
                                                         "gen_ai.e": rule("opt_in")}}},
        refinements={"openai.chat": {"span": "chat", "attributes": {}}})
    assert WEEKLY["differences"](before, after) == [
        ("`gen_ai.a`", "1 value", "also `y`"),
        ("`gen_ai.b`", "int", "double"),
        ("`gen_ai.c`", "an attribute", "outdated, `gen_ai.e` takes its place"),
        ("`gen_ai.d`", "an attribute", "outdated"),
        ("`gen_ai.e`", "unknown", "an attribute, string[]"),
        ("kind of `chat` spans", "client, or internal in the same process", "client"),
        ("`gen_ai.a` on `chat` spans", "required", "required under a condition"),
        ("`gen_ai.b` on `chat` spans", "not asked for", "recommended under a condition"),
        ("`gone` spans", "a type of span", "unknown"),
        ("`openai.chat` spans", "unknown", "a type of span"),
    ]
    assert WEEKLY["differences"](conventions(), conventions()) == []


def test_nobody_has_to_look_when_all_is_well():
    measured = {"release.json": results(), "coming.json": results("v0.2.0-unreleased")}
    assert WEEKLY["to_look_at"]("v0.1.0", measured, "v0.1.0") == []
    page = WEEKLY["page"](measured, [], [("`gen_ai.b`", "int", "double")], "v0.1.0")
    assert "**All is well.** The package carries the last release, v0.1.0" in page
    assert "checks 2,400 spans of 4 instrumentations" in page
    assert "| [v0.2.0-unreleased](https://github.com/open-telemetry/semantic-conventions-genai/tree/c0ffee), 2026-12-29 | 198 of 200, 99.0% | 198 of 200, 99.0% |" in page
    assert "| | v0.1.0 | v0.2.0-unreleased |\n|---|---|---|\n| `gen_ai.b` | int | double |\n" in page
    assert "brillq-signal check traces/*.json --conventions coming.json" in page
    assert page.endswith("\n")
    assert "The same." in WEEKLY["page"](measured, [], [], "v0.1.0")


@pytest.mark.parametrize("release, coming, reason", [
    ("v0.2.0", {}, "v0.2.0 is released, and the package carries v0.1.0"),
    ("v0.1.0", {"not_read": ["a span without a type: x"]}, "coming: a span without a type: x"),
    ("v0.1.0", {"found": 94}, "coming: only 188 of 200 problems of OpenTelemetry's checker are found"),
    ("v0.1.0", {"hold": 90}, "coming: only 180 of 200 reported problems hold"),
])
def test_somebody_has_to_look(release, coming, reason):
    measured = {"release.json": results(), "coming.json": results("coming", **coming)}
    reasons = WEEKLY["to_look_at"](release, measured, "v0.1.0")
    assert reasons == [reason]
    assert f"**Somebody has to look:**\n\n- {reason}\n\n| Conventions |" in WEEKLY["page"](measured, reasons, [], "v0.1.0")


def test_no_problem_at_all_is_no_reason():
    nothing = results(found=0, of=0)
    assert WEEKLY["to_look_at"]("v0.1.0", {"release.json": nothing}, "v0.1.0") == []
