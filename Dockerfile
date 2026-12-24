FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml uv.lock README.md ./
COPY src ./src

# Install exactly what uv.lock pins, the versions the tests run against. --locked
# fails the build if the lock no longer matches pyproject.toml.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv
RUN --mount=from=ghcr.io/astral-sh/uv:0.13.7,source=/uv,target=/bin/uv \
    uv sync --locked --no-dev --no-editable --no-cache --no-python-downloads
ENV PATH=/opt/venv/bin:$PATH

# REPORTMATE_API_URL and REPORTMATE_PASSPHRASE are provided at runtime.
ENTRYPOINT ["reportmate-mcp"]
