# ============================================
# DealFlow Scout – Production Image
# ============================================
# Multi-stage build: install deps in builder, copy only what's needed to runtime.
#
# Build:   docker build -t dealflow-scout .
# Run:     docker run --rm --env-file config/.env -v ./config:/app/config:ro dealflow-scout
# Dry run: docker run --rm dealflow-scout --dry-run
# YC only: docker run --rm --env-file config/.env -v ./config:/app/config:ro dealflow-scout --source yc

# ---------- builder stage ----------
FROM python:3.11-slim AS builder

WORKDIR /build

COPY requirements.txt .
RUN pip install --no-cache-dir --prefix=/install -r requirements.txt

# ---------- runtime stage ----------
FROM python:3.11-slim

LABEL maintainer="DealFlow Scout Team"
LABEL description="Automated startup deal-flow scraper"

# Non-root user for security
RUN groupadd --gid 1000 dealflow && \
    useradd --uid 1000 --gid dealflow --create-home dealflow

WORKDIR /app

# Copy installed packages from builder
COPY --from=builder /install /usr/local

# Copy application code
COPY pipeline/ pipeline/
COPY scrapers/ scrapers/
COPY utils/ utils/
COPY writers/ writers/
COPY main.py .

# Create dirs the app expects (logs, backups) – owned by dealflow user
RUN mkdir -p logs backups && chown -R dealflow:dealflow /app

USER dealflow

# config/ is mounted at runtime (contains credentials.json and .env)
# e.g.  -v ./config:/app/config:ro
VOLUME ["/app/config"]

ENTRYPOINT ["python", "main.py"]
CMD ["--source", "daily"]
