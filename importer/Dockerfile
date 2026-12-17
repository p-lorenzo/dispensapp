# syntax=docker/dockerfile:1

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
# JavaScript runtime required by yt-dlp for YouTube.
COPY --from=denoland/deno:bin /deno /usr/local/bin/deno
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src ./src
# yt-dlp breaks whenever YouTube changes: every --no-cache build takes the newest release.
RUN uv sync --frozen --no-dev && uv pip install --upgrade "yt-dlp[default]"
RUN useradd --uid 1000 --create-home app
USER app
CMD ["/app/.venv/bin/recipe-importer"]
