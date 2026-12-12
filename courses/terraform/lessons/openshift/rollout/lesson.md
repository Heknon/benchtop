---
title: Green apply, broken app
summary: Make a bad release fail the apply, by waiting for the rollout, judging readiness with a probe, and bounding the wait.
kind: config
stage: failure
minutes: 10
concepts: [rollout-waits, partial-apply]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_deployment_v1.go:214
  - target/terraform/internal/command/apply.go#ApplyCommand
runtime: {timeout: 240}
commands:
  - terraform apply -auto-approve -var image=localhost/kestrel/web:9.9
  - oc get pods -n {ws}-shop
  - oc rollout undo deployment/web -n {ws}-shop
checks:
  - id: readiness
    type: k8s
    title: The pods have a readiness probe
    kind: deployment
    namespace: "{ws}-shop"
    name: web
    expect: {'spec.template.spec.containers[0].readinessProbe': {absent: false}}
    hint: "Without one, a container counts as ready the moment it starts. `readiness_probe { http_get { path = \"/healthz\"  port = 8080 } }` (the app serves `/healthz`)."
  - id: bad-fails
    type: probe
    title: A broken release fails the apply, and a good one then succeeds
    run: |
      if terraform apply -auto-approve -input=false -no-color -var image=localhost/kestrel/web:9.9; then
        echo "BAD RELEASE APPLIED GREEN"; exit 1
      fi
      terraform apply -auto-approve -input=false -no-color && oc rollout status deployment/web -n $WS-shop --timeout=60s
    timeout: 240
    fail: "`terraform apply -var image=localhost/kestrel/web:9.9` (an image that doesn't exist) should fail. Then the default image should apply and roll out."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Run `terraform apply -auto-approve -var image=localhost/kestrel/web:9.9` first, then `oc get pods -n {ws}-shop`. Because `wait_for_rollout = false`, Terraform reports success while the new pod sits in `ImagePullBackOff`."
  - "Set `wait_for_rollout = true` and add a `readiness_probe` (`http_get { path = \"/healthz\"  port = 8080 }`) inside the container block so Kubernetes only marks a pod ready once `/healthz` responds."
  - "Add `timeouts { create = \"60s\"  update = \"60s\" }` on `kubernetes_deployment_v1` so a broken release fails in a minute instead of hanging for the 10-minute default."
---

A green `terraform apply` only proves the **API server accepted** your
manifest—not that your app started. For a Deployment, writing the object is the
beginning of a rollout: pods still have to be scheduled, pull their image, boot,
and pass health checks. When `wait_for_rollout` is `false`, Terraform returns
immediately, so a typo in an image tag applies green and nobody notices until
users hit errors.

## Three settings that make an apply meaningful

To ensure a broken release fails the pipeline before it reaches traffic, wire
three pieces together on `kubernetes_deployment_v1`:

```hcl
resource "kubernetes_deployment_v1" "web" {
  # ...
  wait_for_rollout = true # poll until all updated replicas are available

  spec {
    template {
      spec {
        container {
          name  = "httpd"
          image = var.image
          port { container_port = 8080 }

          readiness_probe {
            http_get {
              path = "/healthz"
              port = 8080
            }
            period_seconds    = 2
            failure_threshold = 3
          }
        }
      }
    }
  }

  timeouts {
    create = "60s" # default is 10m; bound it so CI fails fast
    update = "60s"
  }
}
```

- **`wait_for_rollout = true`** (the provider default, explicitly disabled in
  the starter): blocks Terraform until the new ReplicaSet reaches the desired
  number of available replicas.
- **`readiness_probe`**: Without a probe, Kubernetes considers a container
  *Ready* the instant its process launches—even if it cannot serve HTTP. Probing
  `/healthz` on port `8080` guarantees the app is actually answering before a
  pod joins Service endpoints or counts as available.
- **`timeouts`**: Caps how long Terraform waits on a stuck rollout before
  returning an error.

## Partial applies and rollback reality

> [!NOTE]
> Terraform applies resources one by one and **never rolls back** on failure.
> When a Deployment rollout times out, `terraform apply` exits non-zero, **but
> the broken image tag is already written to the cluster and stored in state**
> (on an initial create, Terraform also taints the resource so the next apply
> replaces it).

Meanwhile, Kubernetes's default rolling update strategy protects live traffic:
it will not terminate healthy old pods until new pods become ready. To recover
cleanly, fix the image in Terraform and run `terraform apply` again. Running
`oc rollout undo` is a valid emergency stopgap, but it leaves the cluster
drifted from your Terraform code and state until the next apply reconciles them.

## Do it

The starter deploys `web` in `{ws}-shop` using `var.image` (default
`localhost/kestrel/web:1.1`), with `wait_for_rollout = false` and no readiness
probe.

1. Run `terraform apply -auto-approve -var image=localhost/kestrel/web:9.9` in
   the console, then check `oc get pods -n {ws}-shop` to see a broken image
   apply green.
2. Enable `wait_for_rollout = true`, add a `readiness_probe` hitting `/healthz`
   on port `8080`, and set `timeouts` (`create` and `update`, e.g. `"60s"`).
3. Press **Run** with the default image to verify a healthy rollout succeeds,
   and confirm the checks pass (they test that `:9.9` now fails the apply and
   the default image recovers cleanly).

