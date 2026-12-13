FROM node:24-alpine AS web
WORKDIR /build
COPY ui/package*.json ./ui/
RUN npm --prefix ui ci --no-audit --no-fund
COPY ui ./ui
RUN npm --prefix ui run build

FROM ghcr.io/astral-sh/uv:0.12.13 AS uv
FROM ubuntu:24.04 AS python
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv \
    XDG_CACHE_HOME=/opt/browser-cache

RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates python3 python-is-python3 \
    && rm -rf /var/lib/apt/lists/*

# Only the pinned Streamrip source install needs Git.
FROM python AS acquisition
RUN apt-get update && apt-get install -y --no-install-recommends git
COPY requirements-acquisition.txt requirements-acquisition-overrides.txt /opt/
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/opt/browser-cache/uv \
    uv venv /opt/acquisition \
    && uv pip install --python /opt/acquisition/bin/python -r /opt/requirements-acquisition.txt --override /opt/requirements-acquisition-overrides.txt

FROM python AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/opt/browser-cache/uv \
    uv sync --frozen --no-dev --no-install-project \
    && /app/.venv/bin/playwright install-deps firefox \
    && rm -rf /var/lib/apt/lists/*
# The container only launches the Linux preset. Check the vendor's group
# manifest before omitting font bundles exclusive to macOS and Windows.
RUN --mount=type=secret,id=github_token <<'SETUP'
set -eu
# Authenticate release discovery on shared runners. Local builds can fetch anonymously.
if [ -s /run/secrets/github_token ]; then
    GITHUB_TOKEN="$(cat /run/secrets/github_token)" /app/.venv/bin/camoufox fetch
else
    /app/.venv/bin/camoufox fetch
fi
/app/.venv/bin/python - <<'PYTHON'
import json
import os
import shutil
from pathlib import Path

from camoufox.pkgman import installed_verstr, launch_path

# The CLI can report a failed release lookup with exit status zero.
print("Installed Camoufox", installed_verstr())
if not os.access(launch_path(), os.X_OK):
    raise SystemExit("Camoufox executable is missing or not executable")

for manifest in Path("/opt/browser-cache/camoufox/browsers").glob("*/*/fonts/groups.json"):
    linux = json.loads(manifest.read_text())["readBy"]["lin"]
    if linux:
        for group in ("M", "MW", "W"):
            directory = manifest.parent / group
            if group not in linux and directory.is_dir():
                shutil.rmtree(directory)
PYTHON
find /opt/browser-cache -mindepth 1 -maxdepth 1 ! -name uv -exec chmod -R a+rX {} +
mkdir -p /opt/browser-cache/camoufox/fontconfig
chmod 1777 /opt/browser-cache/camoufox/fontconfig
SETUP
COPY --from=acquisition /opt/acquisition /opt/acquisition
COPY README.md ./
COPY --chmod=0755 crate_digger ./crate_digger
RUN --mount=type=bind,from=uv,source=/uv,target=/usr/local/bin/uv \
    --mount=type=cache,target=/opt/browser-cache/uv \
    uv sync --frozen --no-dev \
    && /app/.venv/bin/python -m compileall -q crate_digger \
    && /app/.venv/bin/python -m crate_digger.integrations.browser \
    && mkdir -p /opt/browser-cache/fontconfig /opt/browser-cache/dconf \
    && chmod 1777 /opt/browser-cache/fontconfig /opt/browser-cache/dconf

RUN install -d -m 0755 /opt/crate-digger /opt/crate-digger/installers /config /data /music /rekordbox \
    && chown 1000:1000 /config /data /music /rekordbox \
    && chmod 1777 /opt/browser-cache

FROM runtime AS server
# The prebuilt UI can change independently of the installed Python application.
COPY --from=web /build/crate_digger/interfaces/api/static/ ./crate_digger/interfaces/api/static/

# Per-commit installers must not invalidate the dependency and browser layers.
COPY config.example.yaml /opt/crate-digger/config.defaults.yaml
COPY installers/ /opt/crate-digger/installers/
COPY scripts/verify_installers.py /opt/crate-digger/verify_installers.py
ARG REQUIRE_NATIVE_INSTALLERS=0
RUN chmod 0755 /opt/crate-digger /opt/crate-digger/installers \
    && chmod 0644 /opt/crate-digger/config.defaults.yaml \
    && if [ "$REQUIRE_NATIVE_INSTALLERS" = 1 ]; then \
      python /opt/crate-digger/verify_installers.py /opt/crate-digger/installers; \
    fi

USER 1000:1000
# Mutable settings live under /config; sessions, secrets and database under /data.
ENV PATH=/app/.venv/bin:$PATH \
    HOME=/data \
    PYTHONUNBUFFERED=1 \
    CRATE_DIGGER_CONFIG=/config/config.yaml \
    CRATE_DIGGER_DATA_DIR=/data \
    CRATE_DIGGER_CONFIG_TEMPLATE=/opt/crate-digger/config.defaults.yaml

# Check the image as its service account before testing fresh mounted volumes.
RUN set -ex; test -r "$CRATE_DIGGER_CONFIG_TEMPLATE"; test -w /config; test -w /data

EXPOSE 8000
HEALTHCHECK --interval=60s --timeout=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=5)"
CMD ["crate-digger", "serve", "--host", "0.0.0.0", "--port", "8000"]
