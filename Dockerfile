# Developer image for Linux. It uses an Ollama server running on the host.
FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY backend/requirements.txt backend/requirements.txt
RUN pip install --no-cache-dir -r backend/requirements.txt
COPY backend backend
COPY configs configs

ENV PYTHONUNBUFFERED=1 \
    OMNISORT_HOST=0.0.0.0 \
    OMNISORT_DATA_DIR=/data \
    OMNISORT_WATCH_FOLDER=/watch \
    OMNISORT_OUTPUT_FOLDER=/output \
    OMNISORT_OLLAMA_URL=http://host.docker.internal:11434

EXPOSE 8000
CMD ["python", "-m", "backend.main"]
