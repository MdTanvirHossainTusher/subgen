# syntax=docker/dockerfile:1
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg tini \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 subgen

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY alembic.ini ./
COPY alembic/ ./alembic/
COPY app/ ./app/

ARG APP_VERSION=dev
ENV APP_VERSION=$APP_VERSION DATA_DIR=/data TMPDIR=/data/tmp
RUN mkdir -p /data/tmp && chown -R subgen:subgen /data
USER subgen
EXPOSE 8000

ENTRYPOINT ["/usr/bin/tini", "--"]
# The same image runs the API (default), the worker (`python -m app.worker`) and migrations
# (`alembic upgrade head`).
CMD ["sh", "-c", "mkdir -p \"$TMPDIR\" && exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*' --workers ${API_WORKERS:-2} --timeout-graceful-shutdown 20"]

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4).status==200 else 1)" || exit 1
