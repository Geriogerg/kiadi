# syntax=docker/dockerfile:1
# The image of the API, of the migrations and of the daily jobs (the command differs). It holds
# the embedding model and the NLI model that classifies the passages (ADR-0030), so the server
# runs without the Hugging Face Hub (roadmap S17, S32).

FROM python:3.13.18-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.12 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first: this layer is rebuilt only when the lock file changes. The ml extra
# (torch, CPU build on Linux; transformers) embeds the queries of the claim search and
# classifies its passages.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra ml --no-install-project
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra ml --no-editable

FROM python:3.13.18-slim
# /data/snapshots: the private copies of the worker's checked pages (S21); a new volume mounted
# there starts from this folder, the user's own.
RUN useradd --system --uid 10001 --no-create-home paroles \
    && mkdir -p /app/models /data/snapshots \
    && chown paroles /app/models /data/snapshots
COPY --from=builder /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/app/models \
    HF_HUB_DISABLE_TELEMETRY=1
WORKDIR /app
# The migrations (the migrate service: alembic upgrade head).
COPY alembic.ini ./
COPY migrations ./migrations
USER paroles
# The weights of every model the default settings name, at their pinned revision. A server
# that names another model builds its own image (docs/ops/deploy.md).
RUN paroles index warm-up
# From here on, no call to the Hub: only the weights above are used.
ENV HF_HUB_OFFLINE=1
EXPOSE 8000
CMD ["uvicorn", "paroles.asgi:create_app", "--factory", "--no-access-log", "--host", "0.0.0.0", "--port", "8000"]
