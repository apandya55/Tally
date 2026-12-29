"""The reader: which form a page is, lining it up, other readings, and several pages at once."""

from __future__ import annotations

import random
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from backend import extraction
from eval import confidence
from eval.alignment import align_to_template
from eval.handwriting import ALLOWED, other_readings, same_answer
from eval.identify import identify
from eval.pipeline import AppleVisionEngine, Prediction
from tools.synth.templates import TEMPLATES

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
FORMS = ["pantry_intake", "event_signin", "survey_8q"]
SIGNALS = {"logp": -0.1, "fit": 0.9, "margin": 6.0, "length": 5.0}


def sample(template_id: str, kind: str = "scan") -> Image.Image:
    return Image.open(SAMPLES / f"practice_{template_id}_{kind}.png").convert("RGB")


@pytest.mark.parametrize("template_id", FORMS)
@pytest.mark.parametrize("kind", ["scan", "photo", "faint"])
def test_a_page_says_which_form_it_is(template_id, kind):
    assert identify(sample(template_id, kind), FORMS) == template_id


@pytest.mark.parametrize("template_id", FORMS)
@pytest.mark.parametrize("turned", [90, 180, 270])
def test_a_turned_page_is_recognized_and_lined_up_upright(template_id, turned):
    page = sample(template_id).rotate(turned, expand=True)
    assert identify(page, FORMS) == template_id
    aligned = align_to_template(page, template_id)
    assert aligned.ok and (aligned.rotation + turned) % 360 == 0


@pytest.mark.parametrize("name, template_id", [("volunteer_signin", "event_signin"), ("client_intake", "pantry_intake")])
def test_the_printable_pilot_forms_are_recognized_once_filled(name, template_id):
    with fitz.open(SAMPLES / "demo_forms" / f"{name}.pdf") as document:
        printed = document[0].get_pixmap(dpi=200, alpha=False)
    page = Image.frombytes("RGB", (printed.width, printed.height), printed.samples)
    draw = ImageDraw.Draw(page)
    font = ImageFont.truetype(str(SAMPLES.parent / "tools/synth/fonts/Caveat-wght.ttf"), 64)
    for field in TEMPLATES[template_id].fields:
        x, y, _, height = field.bbox_frac
        if field.field_type != "checkbox":
            draw.text((x * page.width + 10, (y + height) * page.height - 66), "Dana 0214", font=font, fill=(20, 30, 90))
    for copy in (page, page.resize((850, 1100)), page.rotate(180), page.rotate(90, expand=True)):
        assert identify(copy, FORMS) == template_id


def test_other_paper_matches_no_form():
    noise = Image.fromarray(np.random.default_rng(1).integers(0, 255, (1100, 850), np.uint8)).convert("RGB")
    letter = Image.new("RGB", (850, 1100), "white")
    draw, rng = ImageDraw.Draw(letter), random.Random(2)
    for y in range(80, 1000, 26):
        draw.text((70, y), " ".join(rng.choice(["the", "pantry", "will", "open", "Name", "Date", "on"]) for _ in range(14)), fill="black")
    for page in (noise, letter, Image.new("RGB", (850, 1100), "white")):
        assert identify(page, FORMS) is None
        assert not align_to_template(page, "event_signin").ok


def test_a_page_is_not_lined_up_with_another_form():
    for template_id in FORMS:
        for other in FORMS:
            assert align_to_template(sample(template_id), other).ok is (template_id == other)


def test_other_readings_are_different_answers_with_the_right_shape():
    ranked = [("87345", -1.0), ("87 345", -1.2), ("81345", -2.0), ("8734", -2.5), ("87845", -3.0), ("87346", -4.0), ("97345", -5.0)]
    options = other_readings(ranked, "87345", "zip")
    assert options[0] == "81345" and len(options) <= 3
    assert "87345" not in {same_answer(option, "zip") for option in options}


def test_a_field_says_what_else_it_could_be():
    aligned = align_to_template(sample("event_signin", "photo"), "event_signin")
    fields = extraction.extract_fields("f", "event_signin", aligned.image)
    for field in fields:
        assert isinstance(field["options"], list) and len(field["options"]) <= 3
        assert field["extracted"] not in field["options"]
        assert field["extracted"] or not field["options"]
    if extraction.HANDWRITING:
        assert any(field["options"] for field in fields)


def test_pages_read_together_match_pages_read_alone():
    pages = [(name, align_to_template(sample(name, kind), name).image) for name in FORMS for kind in ("scan", "photo")]

    def read(page):
        return [(f["field_id"], f["extracted"], f["tier"], round(f["confidence"], 6)) for f in extraction.extract_fields("f", *page)]

    alone = [read(page) for page in pages]
    with ThreadPoolExecutor(3) as pool:
        assert list(pool.map(read, pages)) == alone


HELPER = """
import json, sys
for number, line in enumerate(sys.stdin):
    if number == 1:
        sys.exit(3)
    print(json.dumps({"text": "Kessa", "confidence": 0.9}), flush=True)
"""


def test_reading_goes_on_after_the_vision_helper_stops(tmp_path):
    script = tmp_path / "helper.py"
    script.write_text(HELPER)
    engine = AppleVisionEngine([sys.executable, str(script)])
    crop = Image.new("RGB", (300, 60), "white")
    assert engine.predict(crop, "name").text == "Kessa"
    assert engine.predict(crop, "name").text in {"", "Kessa"}  # it dies on this one
    assert engine.predict(crop, "name").text == "Kessa"  # and is started again
    engine.process.kill()


def test_a_field_is_read_without_apple_vision(monkeypatch):
    if not extraction.HANDWRITING:
        pytest.skip("needs the handwriting model")

    class Missing:
        available = False

        def predict(self, *_, **__):
            raise AssertionError("Vision was asked although it is not there")

    monkeypatch.setattr(extraction, "VISION", Missing())
    aligned = align_to_template(sample("event_signin"), "event_signin")
    fields = extraction.extract_fields("f", "event_signin", aligned.image)
    assert sum(bool(field["extracted"]) for field in fields) >= 8


def test_vision_is_only_asked_about_numbers_the_recognizer_doubts(monkeypatch):
    if not extraction.HANDWRITING:
        pytest.skip("needs the handwriting model")
    asked = []

    class Counting:
        available = True

        def predict(self, _crop, field_type="free_text", **__):
            asked.append(field_type)
            return Prediction("apple_vision", "", 0.0)

    monkeypatch.setattr(extraction, "VISION", Counting())
    image = align_to_template(sample("event_signin"), "event_signin").image
    fields = extraction.extract_fields("f", "event_signin", image)
    first = sum(kind in ALLOWED for kind in asked)
    asked.clear()
    monkeypatch.setattr(extraction, "ALWAYS_ASK_VISION", True)
    extraction.extract_fields("f", "event_signin", image)
    numbers = sum(field["field_type"] in ALLOWED and bool(field["extracted"]) for field in fields)
    assert first < sum(kind in ALLOWED for kind in asked) == numbers


def test_words_and_numbers_have_their_own_confidence():
    for kind, text in (("zip", "87345"), ("name", "Kessa")):
        for vision in (None, text, "other"):
            evidence = confidence.Evidence(text, kind, SIGNALS, vision, 0.5)
            assert 0.0 <= confidence.probability_correct(evidence) <= 1.0
        agrees, differs = (confidence.probability_correct(confidence.Evidence(text, kind, SIGNALS, v, 0.5)) for v in (text, "other"))
        assert agrees >= differs


def test_a_plain_yes_or_no_counts_as_easier_than_another_short_word():
    assert "yes_or_no" in confidence.WORD_NAMES
    column = confidence.WORD_NAMES.index("yes_or_no")
    for kind, text, expected in (("text", "Y", 1.0), ("text", "no", 1.0), ("text", "Ny", 0.0), ("name", "No", 0.0)):
        assert confidence.features(confidence.Evidence(text, kind, SIGNALS, None))[column] == expected


@pytest.mark.parametrize(
    ("read", "written"),
    [("9mi", "9 mi"), ("18Mi", "18 mi"), ("1Imi", "11 mi"), ("S min drive", "5 min drive"), ("Miles", "Miles"), ("Slim", "Slim"), ("2x/month", "2x/month")],
)
def test_amounts_are_written_one_way(read, written):
    assert extraction.tidy_amount(read) == written
