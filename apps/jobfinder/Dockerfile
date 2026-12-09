# Python patch version matches apps/jobfinder/.python-version (dev container and CI use it too).
# Runtime image for Job Finder: one image, two entry points (ADR-0005).
#   web:    uvicorn jobfinder.web.app:app --host 0.0.0.0 --port $PORT   (default command)
#   worker: python -m jobfinder.worker
FROM python:3.14.6-slim AS build

ARG UV_VERSION=0.13.9
RUN pip install --no-cache-dir "uv==${UV_VERSION}"

WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_PYTHON_DOWNLOADS=never
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

FROM python:3.14.6-slim

# WeasyPrint system libraries (PDF rendering, ADR-0005): the same set as the dev container
# (.devcontainer/Dockerfile); libharfbuzz-subset0 embeds only the used glyphs of each font.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 10001 app
WORKDIR /app
COPY --from=build --chown=app:app /app/.venv /app/.venv
# PYDANTIC_AI_NO_BANNER keeps the library's start-up banner out of the Cloud Run logs.
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PORT=8080 PYDANTIC_AI_NO_BANNER=1
USER app
EXPOSE 8080
CMD ["sh", "-c", "exec uvicorn jobfinder.web.app:app --host 0.0.0.0 --port ${PORT}"]
