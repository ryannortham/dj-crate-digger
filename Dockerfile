FROM node:24-alpine AS web
WORKDIR /build
COPY ui/package*.json ./ui/
RUN npm --prefix ui ci
COPY ui ./ui
RUN npm --prefix ui run build

FROM mcr.microsoft.com/playwright/python:v1.62.0-noble

COPY --from=ghcr.io/astral-sh/uv:0.12.13 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    XDG_CACHE_HOME=/opt/browser-cache

# Acquisition libraries are isolated from the API/browser dependencies.
COPY requirements-acquisition.txt requirements-acquisition-overrides.txt /opt/
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg git \
    && rm -rf /var/lib/apt/lists/* \
    && uv venv /opt/acquisition \
    && uv pip install --python /opt/acquisition/bin/python -r /opt/requirements-acquisition.txt --override /opt/requirements-acquisition-overrides.txt
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project
RUN uv run --no-sync camoufox fetch \
    && chmod -R a+rX /opt/browser-cache \
    && mkdir -p /opt/browser-cache/camoufox/fontconfig \
    && chmod 1777 /opt/browser-cache/camoufox/fontconfig
COPY crate_digger ./crate_digger
COPY --from=web /build/crate_digger/interfaces/api/static/ ./crate_digger/interfaces/api/static/
RUN uv sync --frozen --no-dev \
    && chmod -R a+rX /app \
    && mkdir -p /opt/browser-cache/fontconfig /opt/browser-cache/dconf \
    && chmod 1777 /opt/browser-cache/fontconfig /opt/browser-cache/dconf

# Browser profile, Tidal session and database live under /data; config and secrets under /config.
ENV PATH=/app/.venv/bin:$PATH \
    HOME=/data \
    PYTHONUNBUFFERED=1 \
    CRATE_DIGGER_CONFIG=/config/config.yaml

EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"
CMD ["crate-digger", "serve", "--host", "0.0.0.0", "--port", "8000"]
