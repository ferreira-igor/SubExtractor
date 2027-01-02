# syntax=docker/dockerfile:1
FROM python:3.14-slim-trixie

ENV DEBIAN_FRONTEND=noninteractive \
    PIP_NO_CACHE_DIR=1 \
    PYTHONUNBUFFERED=1 \
    HOME=/tmp \
    TMPDIR=/tmp \
    XDG_CACHE_HOME=/tmp/.cache \
    PGSRIP_TESSDATA_DIR=/tmp/pgsrip/tessdata

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg \
        mkvtoolnix \
        tesseract-ocr \
        tesseract-ocr-eng \
        tesseract-ocr-por \
        tzdata \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir --upgrade pip \
    && python -m pip install --no-cache-dir -r requirements.txt

COPY subextractor.py ./
COPY subextractor/ ./subextractor/

RUN mkdir -p /media /tmp/.cache /tmp/pgsrip/tessdata \
    && chmod 1777 /tmp/.cache /tmp/pgsrip /tmp/pgsrip/tessdata

ENTRYPOINT ["python", "-m", "subextractor.scheduler"]
