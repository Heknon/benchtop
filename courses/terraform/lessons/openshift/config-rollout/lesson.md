---
title: A config change nobody sees
summary: Make a ConfigMap change reach running pods, by putting a hash of the data on the pod template so the Deployment rolls.
kind: config
stage: failure
minutes: 10
concepts: [secrets-config]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_config_map_v1_data.go#resourceKubernetesConfigMapV1Data
runtime: {timeout: 300}
commands:
  - terraform apply -auto-approve -var 'motd=Summer sale'
  - oc exec -n {ws}-shop deploy/web -- cat /var/www/html/motd.txt
  - oc get configmap site -n {ws}-shop -o jsonpath='{.data.motd\.txt}'
checks:
  - id: live
    type: probe
    title: A new message reaches every pod
    run: |
      msg="Probe $(date +%s)"
      terraform apply -auto-approve -input=false -no-color -var "motd=$msg" >/dev/null
      for p in $(oc get pods -n $WS-shop -l app=web --field-selector=status.phase=Running -o name); do
        got=$(oc exec -n $WS-shop $p -- cat /var/www/html/motd.txt)
        echo "$p: $got"
        [ "$got" = "$msg" ] || exit 1
      done
    timeout: 240
    fail: After `terraform apply -var motd=...`, the ConfigMap changed but a running pod still serves the old text.
  - id: back
    type: probe
    title: The default message comes back the same way
    run: |
      terraform apply -auto-approve -input=false -no-color >/dev/null
      for p in $(oc get pods -n $WS-shop -l app=web --field-selector=status.phase=Running -o name); do
        got=$(oc exec -n $WS-shop $p -- cat /var/www/html/motd.txt)
        echo "$p: $got"
        [ "$got" = "Spring sale: free shipping" ] || exit 1
      done
    timeout: 240
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Apply with `terraform apply -auto-approve -var 'motd=Summer sale'`, then compare `oc get configmap site -n {ws}-shop -o jsonpath='{.data.motd\\.txt}'` with `oc exec -n {ws}-shop deploy/web -- cat /var/www/html/motd.txt`. The ConfigMap updated; the running pod did not."
  - "Because `motd.txt` is mounted with `sub_path`, Kubernetes copies the file once at container start and never updates it. Even without `sub_path`, many apps only read configuration on startup."
  - "Add an annotation inside `spec.template.metadata` (the pod template, not the Deployment's top-level `metadata`) whose value is `sha256(jsonencode(kubernetes_config_map_v1.site.data))` so any data change triggers a rolling update."
---

A Kubernetes Deployment only rolls new pods when its **pod template**
(`spec.template`) changes. A `ConfigMap` is a separate API object: editing
`kubernetes_config_map_v1.site.data` does not touch `spec.template`, so
Terraform updates the ConfigMap, exits green, and the existing pods keep
serving whatever they read at startup.

Whether a running container ever sees a ConfigMap update depends on how it is
mounted:

| How config is consumed | When the pod sees an update |
|---|---|
| Environment variables (`env_from`, `value_from`) | Never, until the pod is restarted |
| Volume mount with `sub_path` | Never, until the pod is restarted |
| Whole ConfigMap volume (no `sub_path`) | After kubelet syncs (~60 s), and only if the app reloads files from disk |

The starter mounts `motd.txt` with `sub_path = "motd.txt"` so it can drop a
single file into `/var/www/html` without masking the rest of the directory.
Because `sub_path` mounts are fixed at container start, running pods will never
pick up a new message on their own.

## Triggering a rollout with a content-hash annotation

The standard Terraform pattern is to put a **checksum of the ConfigMap's data**
in the **pod template's** annotations:

```hcl
resource "kubernetes_deployment_v1" "web" {
  # ...
  spec {
    template {
      metadata {
        labels = { app = "web" }
        annotations = {
          # Placed on spec.template.metadata so a hash change rolls new pods.
          "kestrel.io/config-hash" = sha256(jsonencode(kubernetes_config_map_v1.site.data))
        }
      }
      # ...
    }
  }
}
```

Here is how the pieces fit together:

- `jsonencode(...)` deterministically serializes the `data` map into a string.
- `sha256(...)` hashes it into a compact hex digest suitable for an annotation.
- Terraform computes the hash at **plan time**: when `site.data` changes, the
  annotation changes, the pod template changes, and Kubernetes starts a rolling
  update. Because `wait_for_rollout` is enabled, `terraform apply` does not
  finish until every pod is running with the updated ConfigMap.

> [!WARNING]
> Three common mistakes break this pattern:
> 1. **Putting the annotation on the Deployment's top-level `metadata`**
>    instead of `spec.template.metadata`—updating Deployment metadata does not
>    roll pods.
> 2. **Hashing the ConfigMap's name** (`metadata[0].name`)—the name stays
>    `"site"` when the contents change, so the hash never changes.
> 3. **Using `metadata[0].resource_version`**—it is unknown until apply time and
>    shifts on unrelated metadata edits, causing noisy plans.

The same technique applies to Secrets, with one extra rule: hash a version
input or non-secret digest rather than embedding raw secret values directly in
pod annotations, where they would appear in plaintext in plans and pod specs.

## Do it

The starter deploys namespace `{ws}-shop`, a `site` ConfigMap holding
`motd.txt` (from `var.motd`), and a 2-replica `web` Deployment mounting
`motd.txt` via `sub_path`.

1. Press **Run** to deploy the baseline, then apply a new message with
   `terraform apply -auto-approve -var 'motd=Summer sale'` and run the `oc get`
   and `oc exec` commands to confirm the pod still serves the old text.
2. Add a content-hash annotation of `kubernetes_config_map_v1.site.data` inside
   `spec.template.metadata.annotations` on `kubernetes_deployment_v1.web`.
3. Press **Run** so the default message applies cleanly, then check: the grader
   applies a fresh `motd`, verifies every running pod serves it, and restores
   the default.

