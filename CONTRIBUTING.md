# Development

Run `make setup` to install the Python and frontend dependencies and build the app. Start it with `make dev`. Run `make lint` to check Python, JavaScript and TypeScript and `make audit` for Python and Node dependency advisories.

Use made-up answers in sample forms and screenshots. Run `python tools/check_images.py` before adding images to the repository.

If you change the handwriting model or recognition pipeline, rerun `make results` with the [benchmark data](docs/BENCHMARK.md) and update any published figures that changed.
