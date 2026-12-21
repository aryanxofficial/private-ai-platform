# syntax=docker/dockerfile:1.7
# Simulated AutoSphere systems (Service Management API and its MCP server). Customer-side
# software, not part of the BYON core image. Build from the repository root:
#   docker build -f deployments/autosphere/Dockerfile .
# Networks that intercept TLS can supply their CA as a BuildKit secret named "extra_ca".

FROM python:3.12-slim AS build
ENV PIP_DISABLE_PIP_VERSION_CHECK=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /src
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir "uv==0.11.32"
COPY pyproject.toml uv.lock ./
COPY core/pyproject.toml core/pyproject.toml
COPY deployments/autosphere/pyproject.toml deployments/autosphere/pyproject.toml
COPY benchmarks/pyproject.toml benchmarks/pyproject.toml
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package autosphere --no-install-workspace
COPY deployments/autosphere/src deployments/autosphere/src
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package autosphere --no-editable

FROM python:3.12-slim AS runtime
RUN useradd --system --uid 10002 --no-create-home autosphere
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10002
# Each service sets its own command and port in Compose.
