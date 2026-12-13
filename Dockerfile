# syntax=docker/dockerfile:1.7
# Benchtop: one image for every role.
#   api (default)   the site: UI, API, auth, every course's engine
#   runner          runs learner code, isolated, no credentials
#   controller      operates the RabbitMQ nodes (Docker locally, Kubernetes on OpenShift)
#   kafka-controller  stops and starts the Kafka brokers for experiments
#   terraform-runner  runs learners' terraform and oc commands in their workspaces
#   redislab        real Redis sandboxes for the Redis course (redis-server and
#                   redis-sentinel child processes, one set per run)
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

# Terraform, oc and a provider mirror for the Terraform course: learners'
# `terraform init` installs providers from the image, never the internet.
FROM debian:trixie-slim AS tools
ARG TERRAFORM_VERSION=1.17.3
ARG OC_CHANNEL=stable-4.20
ARG TARGETARCH
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl unzip && rm -rf /var/lib/apt/lists/*
WORKDIR /out
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export CURL_CA_BUNDLE=/run/secrets/ca_bundle SSL_CERT_FILE=/run/secrets/ca_bundle; fi; \
    arch=${TARGETARCH:-amd64}; \
    curl -fsSLo tf.zip "https://releases.hashicorp.com/terraform/${TERRAFORM_VERSION}/terraform_${TERRAFORM_VERSION}_linux_${arch}.zip" \
 && unzip -q tf.zip terraform && rm tf.zip \
 && ocarch=$([ "$arch" = arm64 ] && echo arm64 || echo x86_64) \
 && curl -fsSL "https://mirror.openshift.com/pub/openshift-v4/${ocarch}/clients/ocp/${OC_CHANNEL}/openshift-client-linux.tar.gz" | tar -xz oc
COPY courses/terraform/deploy/terraform/ /mirror-src/
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export SSL_CERT_FILE=/run/secrets/ca_bundle; fi; \
    for d in /mirror-src /mirror-src/extra; do \
      (cd $d && /out/terraform providers mirror -platform=linux_${TARGETARCH:-amd64} /opt/tf-mirror) || exit 1; \
    done; \
    sh /mirror-src/unpack-mirror.sh /opt/tf-mirror

# The Kafka course: a Java 21 runtime and the Kafka 4.3.2 distribution, for learners'
# Java and CLI runs, the order platform's Streams services and the engine's quota steps.
FROM eclipse-temurin:21-jre AS jre
FROM apache/kafka:4.3.2 AS kafka
# Redis 8.2 and its modules (JSON, search, probabilistic, time series) for the Redis
# course's lab and the gigtix scenario: the same build as the official image.
FROM redis:8.2.13 AS redis

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
# git, jq and less for the Terraform course's consoles.
# libstdc++6 for redis-server and its modules (libssl3 comes with the Python image).
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git jq less libstdc++6 && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY server/requirements.txt server/requirements.txt
RUN --mount=type=secret,id=ca_bundle,required=false \
    if [ -f /run/secrets/ca_bundle ]; then export PIP_CERT=/run/secrets/ca_bundle; fi; \
    pip install -r server/requirements.txt
COPY server/benchtop server/benchtop
COPY courses/ courses/
COPY --from=web /web/dist web/dist
COPY --from=collector /build/dist/otelcol-lab /usr/local/bin/otelcol-lab
COPY --from=tools /out/terraform /out/oc /usr/local/bin/
RUN ln -s oc /usr/local/bin/kubectl
COPY --from=redis /usr/local/bin/redis-server /usr/local/bin/redis-cli /usr/local/bin/
COPY --from=redis /usr/local/lib/redis/modules/ /usr/local/lib/redis/modules/
RUN ln -s redis-server /usr/local/bin/redis-sentinel && redis-server --version
COPY --from=tools /opt/tf-mirror /opt/tf-mirror
COPY --from=jre /opt/java/openjdk /opt/java/openjdk
COPY --from=kafka /opt/kafka /opt/kafka
COPY courses/terraform/deploy/terraform/terraformrc /etc/benchtop/terraformrc
ENV JAVA_HOME=/opt/java/openjdk \
    KAFKA_HOME=/opt/kafka \
    PATH=/opt/java/openjdk/bin:$PATH \
    PYTHONPATH=/app/server \
    BENCHTOP_COURSES_DIR=/app/courses \
    BENCHTOP_STATIC_DIR=/app/web/dist \
    HOME=/tmp
# Fail the build on broken course content (missing lessons, bad paths.yaml, clashing ids).
RUN python -m benchtop validate /app/courses
# A default non-root user for plain Docker; OpenShift replaces the UID and keeps GID 0.
RUN useradd --uid 10001 --gid 0 --no-create-home --shell /usr/sbin/nologin benchtop && \
    mkdir -p /app/data /workspaces /var/lib/benchtop/terraform-scenario && \
    chgrp -R 0 /app /workspaces /var/lib/benchtop && chmod -R g=u /app/data /workspaces /var/lib/benchtop
USER 10001
EXPOSE 8000
ENTRYPOINT ["python", "-m", "benchtop"]
CMD ["api"]
