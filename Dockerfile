# syntax=docker/dockerfile:1
FROM python:3.14-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    TZ=America/Sao_Paulo

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        mkvtoolnix \
        tesseract-ocr \
        tesseract-ocr-eng \
        tesseract-ocr-por \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/subextractor
COPY pyproject.toml README.md ./
COPY subextractor/ ./subextractor/

RUN python -m pip install --upgrade pip \
    && python -m pip install . \
    && command -v ffmpeg \
    && command -v ffprobe \
    && command -v mkvmerge \
    && command -v mkvextract \
    && tesseract --list-langs

VOLUME ["/media"]
ENTRYPOINT ["python", "-m", "subextractor.scheduler"]
