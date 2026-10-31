# Sample forms

Run these commands from the repository root to generate the nine practice pages bundled with Tally.

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python tools/synth/generate.py --seed 42 --count 9 --output samples/
```

For other batches, choose a separate output directory. Use `--template` to select a layout and `--difficulty` to select `easy`, `medium`, or `hard`.

Each PNG has a matching `_truth.json` answer key. Field boxes use the original template’s pixel coordinates. Align the page before cropping. For corrected answers, `original_value` is the crossed-out text and `true_value` is the replacement.

The renderer uses fictional names and contact details and three bundled handwriting fonts. Each difficulty setting changes the rotation, contrast, and distortion of the page.
