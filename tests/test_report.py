"""The visual report: well formed, self-contained, and safe with any text in the data."""

import re
import time
import xml.dom.minidom

import pytest

from brillq_signal import _stage
from brillq_signal._stage import (
    Stage,
    cell,
    fit,
    grid,
    listing,
    page,
    printable,
    section,
    text_width,
    wrap,
)
from brillq_signal.cli import main

EVIL = "<script>alert(1)</script>\"'&\x00\x1b[31m\ud800 żółć 日本語 " + "x" * 300


def check(stage, html):
    """What must hold for every picture and report, whatever the data."""
    for theme in ("light", "dark"):
        picture = stage.svg(theme)
        xml.dom.minidom.parseString(picture.encode("utf-8"))
        drawn = re.sub(r"(?s)<style>.*?</style>|<text.*?</text>|<title>.*?</desc>", "", picture)
        assert not re.search(r"\b(nan|inf|None)\b", drawn)
    for text in (stage.svg("light"), html):
        text.encode("utf-8")
        assert "<script" not in text
        assert not re.search(r"""(?:src|href|url\()=?["']?https?://(?!brillq\.today)""", text)
    assert html.startswith("<!DOCTYPE html>")
    assert "Content-Security-Policy" in html


def test_demo_saves_a_report_and_a_picture(tmp_path, capsys):
    target = tmp_path / "new folder" / "report.html"
    assert main(["demo", "--report", str(target)]) == 0
    said = capsys.readouterr()
    assert str(target) in said.err and str(target) not in said.out
    html = target.read_text(encoding="utf-8")
    assert html.startswith("<!DOCTYPE html>") and "<svg" in html and "<script" not in html


def test_the_name_decides_between_light_and_dark(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)  # a relative name is meant for the folder the command was started in
    for name in ("result.svg", "result-dark.svg"):
        assert main(["demo", f"--report={name}"]) == 0
        xml.dom.minidom.parse(str(tmp_path / name))
    assert (tmp_path / "result.svg").read_bytes() != (tmp_path / "result-dark.svg").read_bytes()


def test_demo_explains_its_option_and_refuses_unknown_ones(capsys):
    with pytest.raises(SystemExit) as stop:
        main(["demo", "--help"])
    assert stop.value.code == 0 and "--report FILE" in capsys.readouterr().out
    with pytest.raises(SystemExit) as stop:
        main(["demo", "--colour"])
    assert stop.value.code == 2


def test_every_mark_is_drawn_with_hostile_text():
    stage = Stage(900, 500, EVIL, EVIL)
    y = stage.heading("Test", EVIL + " and more words after it", "and more words", EVIL, "bad")
    stage.box(10, y, 80, 40)
    stage.hatch(10, y, 80, 40)
    stage.curve([(0, 0), (5, 5), (9, 1), (12, 3)])
    stage.curve([(0, 0)])
    stage.ring((50, 50), 20, share=0.0)
    stage.ring((50, 50), 20, share=1.0)
    stage.thread((0, 0), (90, 90), broken=0.5)
    stage.arrow((0, 0), (0, 0))
    stage.loop(10, 10, 60, 30)
    stage.tick(5, 5, 10)
    stage.cross(5, 5, 10)
    stage.note(5, 5, [EVIL, "second line"])
    rows = [[cell(EVIL), cell(EVIL, "code")]] * 3
    check(stage, page(stage, [(EVIL, EVIL)], [section(EVIL, grid([EVIL, "b"], rows)), section("text", listing(EVIL))], "brillq-signal"))


def test_marks_in_all_their_forms():
    stage = Stage(400, 300, "title", "description")
    stage.path("M0 0L9 9", dashed="4 3")
    stage.path("M0 0L9 9Z", fill="gold")
    stage.line((0, 0), (50, 50), twice=True)
    stage.area([(0, 0), (9, 0), (9, 9)], "goldtext")
    stage.dot((5, 5), 3, outline="ink")
    stage.dot((5, 5), 3)
    stage.ring((50, 50), 20, share=0.4)
    assert stage.thread((0, 0), (90, 90)) == (90, 90)
    assert stage.thread((0, 0), (90, 90), pulse=False) == (90, 90)
    snapped = stage.thread((0, 0), (90, 90), broken=0.5)
    assert 0 < snapped[0] < 90 and 0 < snapped[1] < 90
    plain = stage.heading("Test", "A verdict", "words that are not in it")
    assert stage.heading("Test", "A verdict", under="a line below it") > plain
    check(stage, page(stage, [], [], "brillq-signal"))
    bare = Stage(400, 300, "title", "description")
    bare.box(10, 10, 80, 40, fill="none")
    assert bare.svg("light").count("<rect") == 1  # the sheet, and nothing over what lies below the box


def test_long_tables_say_how_much_they_leave_out():
    html = grid(["a"], [[cell(n)] for n in range(25)], limit=10)
    assert html.count("<tr>") == 12 and "15 more" in html


def test_text_is_measured_cut_and_wrapped():
    assert text_width("mmmm", 20) > text_width("iiii", 20)
    assert text_width("ii", 10, "mono") == text_width("mm", 10, "mono")
    short = fit("a sentence that is far too long for this", 120, 16)
    assert short.endswith("…") and text_width(short, 16) <= 120
    assert fit("short", 500, 16) == "short"
    lines = wrap("one two three four five six seven eight", 90, 16, lines=2)
    assert len(lines) == 2 and all(text_width(line, 16) <= 100 for line in lines)
    assert "\x00" not in printable("a\x00b") and printable("a\ud800b").encode("utf-8")


def test_a_long_text_is_cut_at_once():
    text = "words and 日本語 " * 8000
    began = time.perf_counter()
    short = fit(text, 5200, 15)
    assert time.perf_counter() - began < 5
    assert text_width(short, 15) <= 5200 < text_width(text[: len(short) + 1] + "…", 15)


def test_text_that_would_turn_the_page_around():
    assert _stage.printable("a\u202eb\x1bc\x85d\tè שלום\n") == "a\ufffdb\ufffdc\ufffdd\tè שלום\n"
    assert "\u202e" not in cell("fdp\u202e.exe")


def test_the_picture_moves_only_for_people_who_want_it():
    stage = Stage(100, 100, "t", "d")
    stage.line((0, 0), (50, 50))
    assert "prefers-reduced-motion" in stage.svg("light")
    assert "@keyframes" not in stage.svg("light", moving=False)


def test_fonts_are_part_of_the_package():
    assert "font/woff2" in Stage(10, 10, "t", "d").svg("light")
    assert _stage.resources.files("brillq_signal").joinpath("assets/OFL.txt").is_file()
