#!/bin/sh
# unpack-mirror.sh <mirror-dir>: turn `terraform providers mirror` output (zip archives) into
# the unpacked layout, HOST/NAMESPACE/TYPE/VERSION/OS_ARCH/. `terraform init` symlinks an
# unpacked provider from a filesystem mirror instead of extracting it, so each workspace costs
# no disk and no shared, writable plugin cache is needed (Terraform's cache isn't safe for
# concurrent inits, and every learner runs init).
set -eu
cd "$1"
find . -name 'terraform-provider-*.zip' | while read -r z; do
  dir=$(dirname "$z")                                   # ./registry.terraform.io/hashicorp/kubernetes
  base=$(basename "$z" .zip)                            # terraform-provider-kubernetes_3.6.0_linux_amd64
  rest=${base#terraform-provider-*_}                    # 3.6.0_linux_amd64
  version=${rest%%_*}
  platform=${rest#*_}
  mkdir -p "$dir/$version/$platform"
  unzip -oq "$z" -d "$dir/$version/$platform"
  rm "$z"
done
find . -name '*.json' -delete
