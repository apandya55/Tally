"""The first answer from the Mac text reader can be slow. It must not be thrown away."""

from __future__ import annotations

import sys

from PIL import Image

from eval.pipeline import AppleVisionEngine

HELPER = """
import json, sys, time
for number, line in enumerate(sys.stdin):
    time.sleep(0.6 if number == 0 or number == 2 else 0)
    print(json.dumps({"text": f"answer {number}", "confidence": 0.9}), flush=True)
"""


def _engine():
    engine = AppleVisionEngine([sys.executable, "-c", HELPER])
    engine.timeout = 0.2
    return engine


def test_slow_first_answer_is_kept_and_later_ones_still_time_out():
    engine = _engine()
    page = Image.new("RGB", (200, 120), "white")
    assert engine.predict(page).text == "answer 0"
    assert engine.predict(page).text == "answer 1"
    stuck = engine.predict(page)
    assert (stuck.text, stuck.available) == ("", False)
    # A restarted helper has to load again, so it gets the long wait again.
    assert engine.predict(page).text == "answer 0"
    engine.process.kill()


def test_warm_up_uses_the_slow_first_answer():
    engine = _engine()
    engine.warm_up()
    assert engine.predict(Image.new("RGB", (200, 120), "white")).text == "answer 1"
    engine.process.kill()
    AppleVisionEngine([]).warm_up()  # nothing to load on other computers
