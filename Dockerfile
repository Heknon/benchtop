# syntax=docker/dockerfile:1.7
# Benchtop: one image for every role.
#   api (default)   the site: UI, API, auth, every course's engine
#   runner          runs learner code, isolated, no credentials
#   controller      operates the RabbitMQ nodes (Docker locally, Kubernetes on OpenShift)
#   scenario apps   the shop and the order pipeline run from courses/<id>/scenarios
# Runs as any UID (OpenShift's restricted SCC): files are group-0 owned and
# group-writable where needed, and nothing depends on the user existing.

FROM oven/bun:1.4.4 AS web
WORKDIR /web
COPY web/package.json web/bun.lock ./
# Behind a TLS-intercepting proxy? Pass its CA: --secret id=ca_bundle,src=/path/ca.pem
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export NODE_EXTRA_CA_CERTS=/run/secrets/ca_bundle; fi; \
    bun install --frozen-lockfile
COPY web/ ./
RUN bun run build

# A slim Collector (about 38 MB) for the hands-on Collector lessons, run by the runner.
FROM golang:1.23-bookworm AS collector
WORKDIR /build
COPY courses/observability/deploy/collector/builder.yaml .
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi; \
    go install go.opentelemetry.io/collector/cmd/builder@v0.115.0 && \
    CGO_ENABLED=0 builder --config builder.yaml

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export PIP_CERT=/run/secrets/ca_bundle; fi; \
    pip install -r server/requirements.txt
COPY server/benchtop server/benchtop
COPY courses/ courses/
COPY --from=web /web/dist web/dist
COPY --from=collector /build/dist/otelcol-lab /usr/local/bin/otelcol-lab
ENV PYTHONPATH=/app/server \
    BENCHTOP_COURSES_DIR=/app/courses \
    BENCHTOP_STATIC_DIR=/app/web/dist \
    HOME=/tmp
# Fail the build on broken course content (missing lessons, bad paths.yaml, clashing ids).
RUN python -m benchtop validate /app/courses
# A default non-root user for plain Docker; OpenShift replaces the UID and keeps GID 0.
RUN useradd --uid 10001 --gid 0 --no-create-home --shell /usr/sbin/nologin benchtop && \
    mkdir -p /app/data && chgrp -R 0 /app && chmod -R g=u /app/data
USER 10001
EXPOSE 8000
ENTRYPOINT ["python", "-m", "benchtop"]
CMD ["api"]
