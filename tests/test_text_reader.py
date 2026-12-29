"""The first answer from the Mac text reader can be slow. It must not be thrown away."""

from __future__ import annotations

import sys
import time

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


# Fails on every picture until the file exists, like a Vision process that could not load.
BROKEN = """
import json, os, sys
works = os.path.exists(sys.argv[1])
for line in sys.stdin:
    print(json.dumps({"text": "read", "confidence": 0.9} if works else {}), flush=True)
"""


def test_a_helper_that_cannot_load_is_replaced(tmp_path):
    ready = tmp_path / "ready"
    engine = AppleVisionEngine([sys.executable, "-c", BROKEN, str(ready)])
    engine.retry_after = 0.3
    page = Image.new("RGB", (200, 120), "white")
    assert not engine.predict(page).available
    ready.touch()
    assert not engine.predict(page).available  # it waits before loading again
    time.sleep(0.35)
    assert engine.predict(page).text == "read"
    engine.process.kill()


def test_one_unreadable_picture_does_not_restart_the_helper():
    helper = """
import json, sys
for number, line in enumerate(sys.stdin):
    print(json.dumps({} if number in (1, 2) else {"text": f"answer {number}", "confidence": 0.9}), flush=True)
"""
    engine = AppleVisionEngine([sys.executable, "-c", helper])
    page = Image.new("RGB", (200, 120), "white")
    assert [engine.predict(page).text for _ in range(4)] == ["answer 0", "", "", "answer 3"]
    engine.process.kill()
