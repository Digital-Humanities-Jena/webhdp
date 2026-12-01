# backend/Dockerfile

# Stage 1: Builder
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34 AS builder
COPY --from=ghcr.io/astral-sh/uv@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv export --frozen --no-dev --no-emit-project --format requirements-txt > requirements.lock \
    && pip wheel --no-cache-dir --wheel-dir /app/wheels -r requirements.lock

# Stage 2: Final
FROM python:3.11-slim@sha256:7032841967d07aa3353905945dc186901c89b6b319c61425f4439f677a4a8a34

WORKDIR /app

# Create a non-root user with a real home directory for runtime tooling.
RUN groupadd -r hdpuser && useradd -r -m -d /home/hdpuser -g hdpuser hdpuser

# Install from the locked wheelhouse without shipping the build artifacts.
RUN --mount=type=bind,from=builder,source=/app/wheels,target=/wheels \
    pip install --no-cache-dir --no-index /wheels/*

# Copy application code
COPY --chown=hdpuser:hdpuser . .

COPY --chmod=755 backend/entrypoint.sh /entrypoint.sh

# Create directories and set permissions
RUN mkdir -p logs instance backups /shared/sessions /data/local_input /data/local_output && \
    chown hdpuser:hdpuser /app logs instance backups /shared/sessions /data/local_input /data/local_output

# Switch to non-root user
USER hdpuser

# Environment variables
ENV FLASK_ENV=production
ENV PYTHONUNBUFFERED=1

EXPOSE 5000

# Use the entrypoint script to start the container
ENTRYPOINT ["/entrypoint.sh"]
