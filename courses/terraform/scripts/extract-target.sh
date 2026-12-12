#!/usr/bin/env bash
# Build target/: the exact sources this course's citations point at, so
# tools/check_sources.py can verify them. target/ is not committed.
#
#   Terraform 1.17.3, hashicorp/kubernetes 3.6.0, hashicorp/helm 3.3.0 and the
#   OpenShift 4.20 API types (git, shallow, at their tags), and MicroShift's
#   bundled manifests from the image compose.yaml runs.
#
#   scripts/extract-target.sh
#   GIT_BASE=https://git.internal/mirror MICROSHIFT_IMAGE=registry.internal/... scripts/extract-target.sh
#
# GIT_BASE points at a mirror of github.com (air-gapped networks); the default is GitHub.
set -euo pipefail
cd "$(dirname "$0")/.."
SKILL="../../skills/interactive-course-builder"
GIT_BASE="${GIT_BASE:-https://github.com}"
MICROSHIFT_IMAGE="${MICROSHIFT_IMAGE:-ghcr.io/microshift-io/microshift:4.20.0_g153ff0ca9_4.20.0_okd_scos.16-amd64}"
mkdir -p target

clone() {  # clone <dir> <repo> <ref>
  rm -rf "target/$1"
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$3" "$GIT_BASE/$2.git" "target/$1"
  rm -rf "target/$1/.git"
  echo "target/$1: $2 $3"
}
clone terraform hashicorp/terraform v1.17.3
clone terraform-provider-kubernetes hashicorp/terraform-provider-kubernetes v3.6.0
clone terraform-provider-helm hashicorp/terraform-provider-helm v3.3.0
clone openshift-api openshift/api release-4.20

if docker info >/dev/null 2>&1; then
  rm -rf target/microshift-assets && mkdir -p target/microshift-assets
  cid=$(docker create "$MICROSHIFT_IMAGE")
  trap 'docker rm "$cid" >/dev/null' EXIT
  docker cp "$cid:/usr/lib/microshift/." target/microshift-assets/
else
  python3 "$SKILL/tools/extract_image.py" "$MICROSHIFT_IMAGE" /usr/lib/microshift target/microshift-assets
fi
