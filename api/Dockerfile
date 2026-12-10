FROM python:3.11.18-slim-trixie@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

WORKDIR /app

# `upgrade` takes Debian security fixes newer than the base tag. No curl: the healthcheck uses Python.
# pip/setuptools/wheel are pin-bumped past the base image's copies (the old setuptools vendors
# vulnerable wheel and jaraco.context).
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/* \
    && pip install --no-cache-dir pip==26.3 setuptools==84.2.1 wheel==0.48.0

# Build context is the repo root so content/ can be shared with the frontend.
# uv.lock is the pinned lockfile (pyproject.toml lists the direct dependencies). uv is bind-mounted
# for this one step, so it never lands in the image. The runtime dependencies (no dev group) go
# into the system Python under /usr/local, where pip put them before; --inexact leaves the base
# image's own packages (the pip/setuptools/wheel above) alone.
COPY api/pyproject.toml api/uv.lock ./
RUN --mount=from=ghcr.io/astral-sh/uv:0.13.13@sha256:b22461f453ec935bce4a4c3f81f6a0b108868936a28d19ba268187a561bb27af,source=/uv,target=/bin/uv \
    UV_PROJECT_ENVIRONMENT=/usr/local UV_PYTHON=/usr/local/bin/python UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_CACHE=1 \
    uv sync --frozen --no-dev --no-install-project --inexact

COPY api/ ./
# Replace the dev symlink with the real content directory (services, resume, projects)
RUN rm -f ./content
COPY content/ ./content/

# Create non-root user
RUN useradd -m -u 1000 appuser && chown -R appuser:appuser /app
USER appuser

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=5).read()"]

EXPOSE 5000

# Use gunicorn for production
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", "--timeout", "30", "app:app"]