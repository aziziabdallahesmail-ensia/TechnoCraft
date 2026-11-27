FROM ghcr.io/astral-sh/uv:0.12.5 AS uv
FROM python:3.12.14-slim-bookworm
COPY --from=uv /uv /uvx /usr/local/bin/
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,id=technocraft-uv,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY src ./src
COPY db ./db
COPY data ./data
# AI-engine results (scores, incidents, model selection) and the prediction file
COPY artifacts ./artifacts
COPY outputs ./outputs
RUN --mount=type=cache,id=technocraft-uv,target=/root/.cache/uv uv sync --frozen --no-dev
CMD ["uv", "run", "--frozen", "--no-dev", "technocraft", "serve", "--host", "0.0.0.0"]
