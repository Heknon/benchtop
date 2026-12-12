#!/usr/bin/env bash
# Prepare the MicroShift container for the lab. Runs inside it (./lab up does
# `docker exec microshift bash /lab/prepare.sh`) and is safe to run again.
#
#   - kubelet and CRI-O on cgroupfs (systemd inside a container can't own cgroups)
#   - API server certificate valid for the name the lab uses: microshift
#   - no TopoLVM (it needs an LVM volume group); static hostPath volumes instead
#   - the lab's app images tagged locally, so lessons never pull
#   - optional: an extra CA for TLS-intercepting proxies (LAB_EXTRA_CA)
#   - only where the host withholds CAP_SYS_RESOURCE (some sandboxed VMs):
#     a crun wrapper that drops it from container specs
set -euo pipefail
changed=0
put() {  # put <path> : write stdin to path if different
  local tmp; tmp=$(mktemp); cat > "$tmp"
  if ! cmp -s "$tmp" "$1" 2>/dev/null; then mkdir -p "$(dirname "$1")"; mv "$tmp" "$1"; changed=1; else rm -f "$tmp"; fi
}

here=$(cd "$(dirname "$0")" && pwd)
# Drop-in configs (compose also mounts them, so the first boot has them).
for f in $(cd "$here/etc" && find . -type f); do put "/etc/${f#./}" < "$here/etc/$f"; done
rm -f /etc/microshift/config.d/01-disable-storage-csi.yaml

# Static volumes: 40 hostPath directories anyone can write (pods run with
# random UIDs). The lab returns a Released volume to Available when it wipes
# a workspace.
mkdir -p /var/lib/tf-lab/pv
{
  printf 'apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\nresources: [storage.yaml]\n'
} | put /etc/microshift/manifests.d/010-tf-lab-storage/kustomization.yaml
{
  cat <<'Y'
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: lab-local
  annotations: {storageclass.kubernetes.io/is-default-class: "true"}
provisioner: kubernetes.io/no-provisioner
volumeBindingMode: WaitForFirstConsumer
reclaimPolicy: Retain
Y
  for i in $(seq -w 0 39); do
    mkdir -p /var/lib/tf-lab/pv/pv$i && chmod 1777 /var/lib/tf-lab/pv/pv$i
    cat <<Y
---
apiVersion: v1
kind: PersistentVolume
metadata:
  name: lab-pv$i
  labels: {tf-lab/volume: "true"}
spec:
  capacity: {storage: 1Gi}
  accessModes: [ReadWriteOnce]
  persistentVolumeReclaimPolicy: Retain
  storageClassName: lab-local
  hostPath: {path: /var/lib/tf-lab/pv/pv$i, type: Directory}
  nodeAffinity:
    required:
      nodeSelectorTerms:
      - matchExpressions: [{key: kubernetes.io/hostname, operator: Exists}]
Y
  done
} | put /etc/microshift/manifests.d/010-tf-lab-storage/storage.yaml

if [ -n "${LAB_EXTRA_CA:-}" ] && [ -f "$LAB_EXTRA_CA" ]; then
  put /etc/pki/ca-trust/source/anchors/lab-extra.crt < "$LAB_EXTRA_CA"
  update-ca-trust
fi

# CAP_SYS_RESOURCE is bit 24 of the bounding set.
bnd=$(awk '/^CapBnd/ {print $2}' /proc/1/status)
if (( (16#$bnd >> 24 & 1) == 0 )); then
  conmon=$(command -v conmon || ls /usr/libexec/crio/conmon /usr/bin/conmon 2>/dev/null | head -1)
  put /usr/local/bin/crun-nosysres <<'P'
#!/usr/bin/python3
# The host withholds CAP_SYS_RESOURCE: drop it, and oomScoreAdj, from OCI specs.
import json, os, sys
args = sys.argv[1:]
if "create" in args or "run" in args:
    b = "."
    for i, a in enumerate(args):
        if a in ("--bundle", "-b") and i + 1 < len(args): b = args[i + 1]
        elif a.startswith("--bundle="): b = a.split("=", 1)[1]
    p = os.path.join(b, "config.json")
    try:
        s = json.load(open(p)); caps = s.get("process", {}).get("capabilities", {})
        for k in caps: caps[k] = [c for c in caps[k] if c != "CAP_SYS_RESOURCE"]
        s.get("process", {}).pop("oomScoreAdj", None)
        json.dump(s, open(p, "w"))
    except Exception: pass
os.execv("/usr/bin/crun", ["crun"] + args)
P
  chmod +x /usr/local/bin/crun-nosysres
  put /etc/crio/crio.conf.d/99-zz-runtime.conf <<Y
[crio.runtime]
default_runtime = "crunshim"
[crio.runtime.runtimes.crunshim]
runtime_path = "/usr/local/bin/crun-nosysres"
runtime_type = "oci"
runtime_root = "/run/crun"
monitor_path = "$conmon"
Y
fi

if [ "$changed" = 1 ]; then
  echo "prepare: configuration changed, restarting CRI-O and MicroShift"
  systemctl restart crio
  systemctl restart microshift
fi

export KUBECONFIG=/var/lib/microshift/resources/kubeadmin/kubeconfig
timeout 600 bash -c 'until oc get --raw /readyz >/dev/null 2>&1 && oc get nodes 2>/dev/null | grep -q " Ready"; do sleep 5; done'
# Left over from the image's defaults.
oc delete namespace topolvm-system --ignore-not-found --wait=false >/dev/null || true
oc delete storageclass topolvm-provisioner --ignore-not-found >/dev/null || true
oc get mutatingwebhookconfiguration,validatingwebhookconfiguration -o name | { grep topolvm || true; } | xargs -r oc delete >/dev/null

# App images: every tag is the UBI httpd image; content comes from ConfigMaps.
export PODMAN_IGNORE_CGROUPSV1_WARNING=1
base=registry.access.redhat.com/ubi9/httpd-24:latest
podman image exists "$base" || podman pull -q "$base" >/dev/null
# The kestrel web app: httpd with a page that names its version, and /healthz.
# Built only when missing, so a rerun is quick.
for t in 1.0 1.1 2.0; do
  if ! podman image exists "localhost/kestrel/web:$t" ||
     [ "$(podman image inspect -f '{{index .Labels "lab.kestrel.version"}}' "localhost/kestrel/web:$t")" != "$t" ]; then
    d=$(mktemp -d /tmp/kestrel-web.XXXX)
    printf '<h1>Kestrel web %s</h1>\n' "$t" > "$d/index.html"
    echo ok > "$d/healthz"
    printf 'FROM %s\nLABEL lab.kestrel.version=%s\nCOPY index.html healthz /var/www/html/\n' "$base" "$t" > "$d/Containerfile"
    podman build -q -t "localhost/kestrel/web:$t" "$d" >/dev/null
    rm -rf "$d"
  fi
done
# The lab's admin kubeconfig, for the name the lab uses.
if [ -d /lab-out ]; then
  install -m 0644 /var/lib/microshift/resources/kubeadmin/microshift/kubeconfig /lab-out/admin.kubeconfig
fi
echo "prepare: ok"
