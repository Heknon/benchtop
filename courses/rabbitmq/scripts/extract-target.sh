#!/usr/bin/env bash
# Copy the RabbitMQ install out of the broker image into target/, so lessons and
# course artifacts can cite real files (config schema, CLI tools, plugins) and
# tools/check_sources.py can verify every citation. target/ is not committed.
set -euo pipefail
IMAGE="${1:-rabbitmq:3.13-management}"
cd "$(dirname "$0")/.."
rm -rf target && mkdir -p target
cid=$(docker create "$IMAGE")
trap 'docker rm "$cid" >/dev/null' EXIT
docker cp "$cid:/opt/rabbitmq/." target/
echo "extracted $IMAGE into target/"
