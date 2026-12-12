#!/usr/bin/env bash
# Build target/: the exact sources this course's lesson citations point at, so
# tools/check_sources.py can verify them. target/ is not committed.
#
#   OpenTelemetry Python 1.45.2 and contrib 0.66b2 (server/requirements.txt pins),
#   and the Collector and Collector contrib 0.115.0 components that
#   deploy/collector/builder.yaml builds into otelcol-lab.
#
#   scripts/extract-target.sh
#   GIT_BASE=https://git.internal/mirror scripts/extract-target.sh   # a mirror of github.com
set -euo pipefail
cd "$(dirname "$0")/.."
GIT_BASE="${GIT_BASE:-https://github.com}"
mkdir -p target

clone() {  # clone <dir> <repo> <ref> [sparse paths...]
  local dir=$1 repo=$2 ref=$3; shift 3
  rm -rf "target/$dir"
  if [ $# -gt 0 ]; then
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$ref" --filter=blob:none --sparse "$GIT_BASE/$repo.git" "target/$dir"
    git -C "target/$dir" sparse-checkout set "$@"
  else
    git -c advice.detachedHead=false clone -q --depth 1 --branch "$ref" "$GIT_BASE/$repo.git" "target/$dir"
  fi
  rm -rf "target/$dir/.git"
  echo "target/$dir: $repo $ref"
}
clone opentelemetry-python open-telemetry/opentelemetry-python v1.45.2
clone opentelemetry-python-contrib open-telemetry/opentelemetry-python-contrib v0.66b2 \
  opentelemetry-distro opentelemetry-instrumentation \
  instrumentation/opentelemetry-instrumentation-fastapi instrumentation/opentelemetry-instrumentation-httpx \
  instrumentation/opentelemetry-instrumentation-requests instrumentation/opentelemetry-instrumentation-logging
clone opentelemetry-collector open-telemetry/opentelemetry-collector v0.115.0 \
  receiver/otlpreceiver processor/batchprocessor processor/memorylimiterprocessor \
  exporter/otlphttpexporter exporter/debugexporter
clone opentelemetry-collector-contrib open-telemetry/opentelemetry-collector-contrib v0.115.0 \
  processor/filterprocessor processor/attributesprocessor processor/resourceprocessor \
  processor/transformprocessor processor/tailsamplingprocessor processor/probabilisticsamplerprocessor \
  processor/redactionprocessor connector/spanmetricsconnector connector/countconnector \
  connector/routingconnector pkg/ottl
