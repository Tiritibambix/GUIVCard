# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# The interface. Built here so the image needs no Node at runtime and the
# published bundle is reproducible: npm ci installs exactly package-lock.json.
#
# Pinned to BUILDPLATFORM, not TARGETPLATFORM: the bundle is JS/CSS/HTML and
# does not depend on the target architecture, and running Node under QEMU for
# linux/arm64 crashes with "qemu: uncaught target signal 4 (Illegal
# instruction)" — buildkit then waits on the dead process until GitHub kills
# the job at six hours. One build on the native runner, one copy into every
# target stage.
# ---------------------------------------------------------------------------
FROM --platform=$BUILDPLATFORM node:22-alpine AS interface

WORKDIR /ui

COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY web/ ./
# Built into /ui/dist rather than the repository's app/static/app, which is
# where vite.config.ts puts it for local development.
RUN npm run build -- --outDir dist --emptyOutDir

FROM python:3.11-slim AS builder

# Today's dependencies are all pure Python and install from wheels, but a
# transitive one may need building on arm64. The toolchain is free here, since
# this stage is discarded.
RUN apt-get update && \
    apt-get install -y --no-install-recommends \
        gcc \
        python3-dev \
        libssl-dev \
        build-essential && \
    rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# Only requirements.txt is copied, so editing the app does not invalidate this
# layer and rebuild every dependency.
COPY app/requirements.txt .
RUN pip install --no-cache-dir --upgrade pip setuptools wheel && \
    pip install --no-cache-dir -r requirements.txt


# ---------------------------------------------------------------------------
# Runtime stage — the virtualenv, the app, and nothing else to build with.
# ---------------------------------------------------------------------------
FROM python:3.11-slim

# curl serves the container healthcheck in docker-compose.yml. It is the only
# package the runtime image adds.
RUN apt-get update && \
    apt-get install -y --no-install-recommends curl && \
    rm -rf /var/lib/apt/lists/*

COPY --from=builder /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"

# The application is a package, so the import root is the directory above it:
# app/carddav/ and app/vcard/ are reached as app.carddav and app.vcard.
WORKDIR /srv

COPY app/ ./app/
COPY static ./app/static/
COPY --from=interface /ui/dist ./app/static/app/

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1

EXPOSE 5000

# One worker, with threads for concurrency. app/gunicorn.conf.py explains why
# and refuses to start with more than one, so the reason cannot be lost to a
# tuning change the way a comment on a command line can.
CMD ["gunicorn", "-c", "app/gunicorn.conf.py", "app.app:app"]
