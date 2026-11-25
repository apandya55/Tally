FROM node:20-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY LICENSE THIRD_PARTY_NOTICES.md ./
COPY frontend/app/fonts/*-OFL.txt ./licenses/fonts/
COPY backend/ ./backend/
COPY eval/ ./eval/
COPY samples/ ./samples/
COPY tools/synth/ ./tools/synth/
COPY --from=frontend-build /frontend/out/ ./frontend/out/

ENV TALLY_DATA_DIR=/app/.tally-data
ENV PYTHONUNBUFFERED=1

RUN useradd --create-home --uid 10001 tally \
    && mkdir -p /app/.tally-data \
    && chown -R tally:tally /app
USER tally

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl --fail http://127.0.0.1:8000/api/health || exit 1

CMD ["python", "-m", "uvicorn", "backend.app:app", "--host", "0.0.0.0", "--port", "8000"]
