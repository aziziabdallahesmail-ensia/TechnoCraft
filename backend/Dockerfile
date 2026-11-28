# Build context: repository root (see compose.yaml), so the shared data/ folder is available.
FROM ghcr.io/astral-sh/uv:0.12.5 AS uv
FROM python:3.12.14-slim-bookworm AS runtime
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PATH="/app/.venv/bin:$PATH" \
    TECHNOCRAFT_DATA_DIR=/app/data
WORKDIR /app
COPY backend/pyproject.toml backend/uv.lock backend/.python-version ./
RUN --mount=type=cache,id=technocraft-uv,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY backend/src ./src
COPY backend/db ./db
COPY data ./data
# AI-engine results (scores, incidents, model selection) and the prediction file
COPY backend/artifacts ./artifacts
COPY backend/outputs ./outputs
RUN --mount=type=cache,id=technocraft-uv,target=/root/.cache/uv uv sync --frozen --no-dev
# Images already contain the locked environment; startup must not rebuild/download packages.
CMD ["uv", "run", "--frozen", "--no-dev", "--no-sync", "technocraft", "serve", "--host", "0.0.0.0"]

FROM runtime AS profiling
ENV NUMBA_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
RUN --mount=type=cache,id=technocraft-uv,target=/root/.cache/uv uv sync --frozen --no-dev --extra profiling
CMD ["uv", "run", "--frozen", "--no-dev", "--no-sync", "--extra", "profiling", "technocraft", "profile-worker"]

FROM runtime AS detection
# torch ships very large modules whose bytecode compilation can exceed uv's default 60 s
# per-file limit on slower or busy build machines; 0 disables the limit.
ENV NUMBA_NUM_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 UV_COMPILE_BYTECODE_TIMEOUT=0
# libgomp1 (OpenMP) is required by LightGBM. Some networks drop plain-HTTP connections to the
# Debian CDN, so use HTTPS and retry the whole step a few times before failing the build.
RUN sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources \
    && for attempt in 1 2 3 4 5; do \
        apt-get -o Acquire::Retries=5 -o Acquire::https::Timeout=30 update \
        && apt-get -o Acquire::Retries=5 -o Acquire::https::Timeout=30 install -y \
            --no-install-recommends libgomp1 \
        && break; \
        if [ "$attempt" = 5 ]; then exit 1; fi; \
        echo "apt attempt $attempt failed; retrying"; sleep 5; \
    done \
    && rm -rf /var/lib/apt/lists/*
RUN --mount=type=cache,id=technocraft-uv,target=/root/.cache/uv uv sync --frozen --no-dev --extra detection
CMD ["uv", "run", "--frozen", "--no-dev", "--no-sync", "--extra", "detection", "technocraft", "detection-worker"]
