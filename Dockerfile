FROM docker.m.daocloud.io/library/python:3.13-slim

USER root

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml README.md uv.lock ./
COPY src ./src

RUN pip install --upgrade pip \
    && pip install uv \
    && uv sync --frozen --no-dev

RUN mkdir -p /app/conf /app/downloads /app/logs

EXPOSE 7000

CMD ["cb-tools"]
