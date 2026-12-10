# Multi-stage build for production optimization
# Base image pinned by digest: python:3.12-slim (Debian trixie, Python 3.12.16, built 2026-11-24).
# To update: docker buildx imagetools inspect python:3.12-slim, then replace the digest.
ARG PYTHON_IMAGE=python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016

FROM ${PYTHON_IMAGE} AS builder

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    gcc \
    && rm -rf /var/lib/apt/lists/*

# Set work directory
WORKDIR /app

# Copy requirements and install Python dependencies
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --no-cache-dir -r requirements.txt

# Production stage
FROM ${PYTHON_IMAGE}

# Set environment variables
ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

# Install runtime dependencies. upgrade pulls Debian security fixes newer than the pinned base.
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Non-root runtime user. Application code stays root-owned (read-only for it).
RUN useradd --create-home --uid 10001 --user-group app

# Set work directory
WORKDIR /app

# Copy Python packages from builder stage
COPY --from=builder /usr/local/lib/python3.12/site-packages /usr/local/lib/python3.12/site-packages
COPY --from=builder /usr/local/bin /usr/local/bin

# pip is build-time only. Its vendored setuptools copy is flagged by scanners (CVE-2025-47273).
# rm, not "pip uninstall": base (25.x) and builder (26.x) pip overlap here and uninstall removes only one.
RUN rm -rf /usr/local/lib/python3.12/site-packages/pip /usr/local/lib/python3.12/site-packages/pip-*.dist-info /usr/local/bin/pip /usr/local/bin/pip3*

# Copy application code
COPY . .

# Only logs/ and data/ are writable. Host bind mounts need the same owner:
#   sudo chown -R 10001:10001 logs data
RUN mkdir -p /app/logs /app/data && chown app:app /app/logs /app/data

USER app

# Health check
HEALTHCHECK --interval=30s --timeout=30s --start-period=5s --retries=3 \
    CMD curl -f http://localhost:8001/ || exit 1

# Expose port
EXPOSE 8001

# Run the application
CMD ["python", "run.py"]
