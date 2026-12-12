---
title: Helm releases and a failed upgrade
summary: Deploy a local chart with helm_release, and make a bad upgrade roll itself back with atomic, wait and a short timeout.
kind: config
stage: failure
minutes: 12
concepts: [helm-release]
assumes: [openshift/provider-auth]
sources:
  - target/terraform-provider-helm/helm/resource_helm_release.go:123
  - target/terraform-provider-helm/helm/resource_helm_release.go:624
runtime: {timeout: 300}
commands:
  - terraform apply -auto-approve -var image_tag=9.9
  - oc get secrets -n {ws}-shop -l owner=helm -L version,status
  - oc get pods -n {ws}-shop
checks:
  - id: deployed
    type: k8s
    title: The `shop` release is deployed
    kind: secret
    namespace: "{ws}-shop"
    selector: owner=helm,name=shop,status=deployed
    count: 1
    hint: Helm keeps each revision as a Secret labelled `owner=helm`, `name`, `version` and `status`.
  - id: route
    type: http
    title: The chart's Route serves the app
    scheme: https
    host: "shop-{ws}-shop.{apps}"
    contains: Kestrel web 1.1
  - id: rollback
    type: probe
    title: A bad tag fails the apply and leaves the release on a good revision
    run: |
      if terraform apply -auto-approve -input=false -no-color -var image_tag=9.9 >/tmp/bad.txt 2>&1; then
        echo "the bad upgrade applied green"; exit 1
      fi
      latest=$(oc get secrets -n $WS-shop -l owner=helm,name=shop -o json | jq -r '.items | max_by(.metadata.labels.version | tonumber) | .metadata.labels.version + " " + .metadata.labels.status')
      image=$(oc get deployment shop -n $WS-shop -o jsonpath='{.spec.template.spec.containers[0].image}')
      echo "latest revision: $latest; image: $image"
      terraform apply -auto-approve -input=false -no-color >/dev/null 2>&1
      case "$latest" in *" deployed") ;; *) exit 1 ;; esac
      [ "$image" = "localhost/kestrel/web:1.1" ]
    timeout: 280
    fail: "After `-var image_tag=9.9`, the newest revision isn't `deployed`, or the Deployment still points at the bad tag. Without `atomic`, a failed upgrade stays failed."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Try the bad tag: `terraform apply -auto-approve -var image_tag=9.9`, then list the release Secrets. The newest revision is `failed`, and the Deployment points at `9.9`."
  - "`wait = true` makes Helm wait until resources are ready, up to `timeout` seconds. On its own, a timeout only marks the release failed."
  - "`atomic = true` rolls back to the last good revision when the upgrade fails; `cleanup_on_fail = true` deletes resources the failed upgrade created."
---

`helm_release` manages a Helm chart through the same install-or-upgrade lifecycle as `helm upgrade --install`. Terraform tracks the release configuration in its state, while Helm records every revision inside the release's namespace as a Kubernetes Secret (such as `sh.helm.release.v1.shop.v2`) labelled with `owner=helm`, `name`, `version`, and `status`.

## Preventing half-broken upgrades

What happens when someone ships a nonexistent image tag or a broken template depends on four arguments on `helm_release`:

| Settings | Result when an upgrade ships a broken image tag |
|---|---|
| `wait = false` | Apply exits green immediately; pods fail in `ImagePullBackOff` afterwards with no CI signal |
| `wait = true` (default) + `timeout` | Helm waits up to `timeout` seconds, then fails; the latest revision stays `failed` and the Deployment still points at the bad tag |
| `+ atomic = true` | Apply fails **and** Helm rolls back automatically, creating a new `deployed` revision with the last good spec |
| `+ cleanup_on_fail = true` | Also removes any brand-new objects that only the failed revision created |

Without `atomic`, a Deployment's rolling update may keep old pods serving traffic, but the Helm release itself is stuck in `failed` and the cluster's desired spec still references the broken tag until someone intervenes manually.

```hcl
resource "helm_release" "payments" {
  name      = "payments"
  namespace = kubernetes_namespace_v1.payments.metadata[0].name
  chart     = "${path.module}/chart" # or set repository + chart + pinned version

  values = [yamlencode({
    image = { tag = var.image_tag }
  })]

  wait            = true # wait until workloads are Ready
  timeout         = 60   # fail fast instead of waiting the 300s default
  atomic          = true # roll back to the previous good revision on failure
  cleanup_on_fail = true # delete newly added resources from the failed upgrade
}
```

For charts fetched from a remote repository (`repository` + `chart`), always pin `version` so a routine `terraform apply` never pulls a surprise chart upgrade.

## Production hazards

- **Tune `timeout` to your app**: The default is 300 seconds. Set it slightly above your normal rollout time so healthy releases succeed, while broken ones roll back promptly instead of hanging CI.
- **State after an atomic rollback**: Because the apply failed after rolling back in the cluster, the next `terraform plan` shows the difference between the rolled-back cluster and your config. Applying the good tag again brings state and cluster back into sync.

## Do it

Your starter `main.tf` deploys the local `./chart` as `helm_release.shop` in `{ws}-shop` with `var.image_tag` (default `"1.1"`), `wait = true`, and `timeout = 60`.

1. Press **Run** to deploy revision 1 (`1.1`), then simulate a bad release with `terraform apply -auto-approve -var image_tag=9.9`. Run `oc get secrets -n {ws}-shop -l owner=helm -L version,status` and `oc get pods -n {ws}-shop` to see the release stuck in `failed`.
2. Add `atomic = true` and `cleanup_on_fail = true` to `helm_release.shop` (keeping `wait = true` and `timeout = 60`).
3. Press **Run** to converge on tag `1.1`, then verify that retrying `image_tag=9.9` fails the apply while leaving the latest revision `deployed` on `1.1`. Finish with **Run** so the plan is clean.
