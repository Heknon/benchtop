#!/usr/bin/env bash
# Copy the RabbitMQ install out of the broker image into target/, so lessons and
# course artifacts can cite real files (config schema, CLI tools, plugins) and
# tools/check_sources.py can verify every citation. target/ is not committed.
#
#   scripts/extract-target.sh                                   # rabbitmq:3.13.7-management
#   scripts/extract-target.sh registry.internal/mirror/rabbitmq:3.13.7-management
#
# Uses Docker when a daemon answers; otherwise pulls the image's layers straight
# from the registry (Docker Hub, or the internal mirror you name).
set -euo pipefail
IMAGE="${1:-rabbitmq:3.13.7-management}"
cd "$(dirname "$0")/.."
SKILL="../../skills/interactive-course-builder"
if docker info >/dev/null 2>&1; then
  rm -rf target && mkdir -p target
  cid=$(docker create "$IMAGE")
  trap 'docker rm "$cid" >/dev/null' EXIT
  docker cp "$cid:/opt/rabbitmq/." target/
  echo "extracted $IMAGE into target/"
else
  python3 "$SKILL/tools/extract_image.py" "$IMAGE" /opt/rabbitmq target
fi
