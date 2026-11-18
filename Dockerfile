# syntax=docker/dockerfile:1.7
FROM python:3.11-slim-bookworm AS builder

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src:/usr/local/lib/python3.11/site-packages

COPY . /app

RUN python -m pip install --upgrade pip && \
    python -m pip install --prefix=/install -e '.[rag]' && \
    mkdir -p /data/pergamos_index

FROM gcr.io/distroless/python3-debian12:nonroot

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/src:/usr/local/lib/python3.11/site-packages

COPY --from=builder /install /usr/local
COPY --from=builder /app/src /app/src
COPY --from=builder /app/tests /app/tests
COPY --chown=65532:65532 --from=builder /data/pergamos_index /data/pergamos_index

USER nonroot:nonroot

ENTRYPOINT ["/usr/bin/python3", "-m", "pergamos.server"]
