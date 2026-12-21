# syntax=docker/dockerfile:1.7
# BYON core API image. Build from the repository root:
#   docker build -f core/Dockerfile .
# Networks that intercept TLS can supply their CA as a BuildKit secret named
# "extra_ca"; it is used only while installing dependencies and is not kept in the image.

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
# Workspace manifests first, so the dependency layer is cached across code changes.
COPY pyproject.toml uv.lock ./
COPY core/pyproject.toml core/pyproject.toml
COPY deployments/autosphere/pyproject.toml deployments/autosphere/pyproject.toml
COPY benchmarks/pyproject.toml benchmarks/pyproject.toml
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package byon --no-install-workspace
COPY core/src core/src
RUN --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --frozen --no-dev --package byon --no-editable

FROM python:3.12-slim AS runtime
RUN useradd --system --uid 10001 --no-create-home byon \
    && mkdir -p /var/lib/byon/audit-checkpoints \
    && chown 10001 /var/lib/byon/audit-checkpoints && chmod 700 /var/lib/byon/audit-checkpoints
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --retries=5 \
    CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "--factory", "byon.api.app:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-server-header"]
