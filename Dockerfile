FROM python:3.12-slim AS base

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    UV_LINK_MODE=copy \
    UV_NO_CACHE=1 \
    TZ=UTC

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        tini \
        tzdata \
 && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.4 /uv /uvx /usr/local/bin/

RUN useradd -m -u 1000 -s /bin/bash bot
WORKDIR /app

COPY --chown=bot:bot pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

COPY --chown=bot:bot src ./src
COPY --chown=bot:bot config ./config
COPY --chown=bot:bot migrations ./migrations
COPY --chown=bot:bot scripts ./scripts

RUN mkdir -p /app/data /app/logs && chown -R bot:bot /app

USER bot

ENTRYPOINT ["/usr/bin/tini", "--"]

CMD ["uv", "run", "python", "-m", "src.cli.run_live"]

HEALTHCHECK --interval=60s --timeout=10s --start-period=120s --retries=3 \
  CMD uv run python -m src.telemetry.heartbeat || exit 1

