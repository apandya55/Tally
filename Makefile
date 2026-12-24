.PHONY: setup dev lint test audit results

PY := .venv/bin/python
CACHE ?= $(HOME)/.cache/tally-data

setup:            ## Python environment, Apple Vision helper, browser files
	./dev.sh --setup-only
	$(PY) -m pip install -q -r requirements-dev.txt
	cd frontend && npm ci && npm run build

dev:
	./dev.sh

lint:
	$(PY) -m ruff check backend eval tools research tests
	cd frontend && npm run lint && npm run typecheck

test:
	$(PY) -m pytest -v

audit:
	$(PY) -m pip_audit -r requirements.txt
	cd frontend && npm audit --audit-level=high

results:          ## Rerun the published benchmarks (needs the NIST files, see docs/BENCHMARK.md)
	$(PY) research/handwriting/compare.py --fields $(CACHE)/fields --json docs/results/nist-fields.json
	$(PY) research/handwriting/calibrate.py test --cache $(CACHE) --pages 500 --splits test
	TALLY_VISION_COMMAND=off $(PY) research/handwriting/calibrate.py test --cache $(CACHE) --pages 300 --splits test --out docs/results/real-ink-no-vision.json
	$(PY) research/handwriting/added_layouts.py --cache $(CACHE) --pages 500
	$(PY) research/handwriting/paragraph.py --pages $(CACHE)/sd19_page/hsf_page --forms 100 --json docs/results/nist-paragraph.json
