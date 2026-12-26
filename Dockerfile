# ---- build stage: install dependencies with uv ----
FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.9 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

# ---- run stage: small image, non-root user ----
FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends redis-server \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home app
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
COPY --chown=app:app . .
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s CMD python -c "import os, urllib.request; urllib.request.urlopen('http://localhost:' + os.getenv('PORT', '8000') + '/health')"
# Start a local Redis when no external one is configured, apply migrations, then serve.
# Free hosts like Render give us a single container, so bundling Redis keeps the deploy self-contained.
CMD ["sh", "-c", "if [ -z \"$REDIS_URL\" ]; then redis-server --daemonize yes --bind 127.0.0.1 --port 6379 --save '' --appendonly no --dir /tmp --logfile /tmp/redis.log; export REDIS_URL=redis://127.0.0.1:6379/0; fi; echo \"Redis: $(redis-cli -h 127.0.0.1 -p 6379 ping 2>&1)\"; tail -5 /tmp/redis.log 2>/dev/null; alembic upgrade head && exec fastapi run app/main.py --port ${PORT:-8000} --proxy-headers"]
