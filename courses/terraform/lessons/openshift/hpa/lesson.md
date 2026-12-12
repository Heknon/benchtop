---
title: Terraform versus the autoscaler
summary: Stop every apply from resetting the replica count an autoscaler chose, with ignore_changes on one field and nothing more.
kind: config
stage: failure
minutes: 8
concepts: [replicas-vs-hpa, ignore-changes]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_horizontal_pod_autoscaler_v2.go#resourceKubernetesHorizontalPodAutoscalerV2
  - target/terraform/internal/configs/resource.go:66
runtime: {timeout: 240}
commands:
  - oc scale deployment web -n {ws}-shop --replicas=4
  - terraform plan
  - oc get hpa,deployment -n {ws}-shop
checks:
  - id: hpa
    type: k8s
    title: The autoscaler targets the Deployment
    kind: horizontalpodautoscaler
    namespace: "{ws}-shop"
    name: web
    expect: {spec.scaleTargetRef.name: web, spec.maxReplicas: 6}
  - id: scaled
    type: probe
    title: After a scale-up, plan is clean and apply keeps 4 pods
    run: |
      oc scale deployment web -n $WS-shop --replicas=4 >/dev/null
      terraform plan -input=false -no-color -detailed-exitcode >/tmp/plan.txt; code=$?
      if [ $code -ne 0 ]; then grep -E 'replicas|~|#' /tmp/plan.txt | head -8; exit 1; fi
      terraform apply -auto-approve -input=false -no-color >/dev/null
      n=$(oc get deployment web -n $WS-shop -o jsonpath='{.spec.replicas}')
      echo "replicas after apply: $n"
      [ "$n" = 4 ]
    timeout: 180
    fail: "With the autoscaler at 4 pods (simulated with `oc scale`), the plan wants `replicas = \"4\" -> \"2\"`, and an apply would undo the scale-up."
  - id: image
    type: plan
    title: An image change is still planned
    vars: {image: "localhost/kestrel/web:2.0"}
    where: {address: kubernetes_deployment_v1.web, action: update}
    count: 1
    hint: Ignore only `spec[0].replicas`. Ignoring all of `spec`, or `all`, hides real changes too.
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "The lab has no metrics server, so the autoscaler won't scale by itself here. `oc scale deployment web --replicas=4` does what it would."
  - "Terraform's `replicas` and the autoscaler both write `spec.replicas`. Whoever writes last wins, and Terraform writes on every apply."
  - "`lifecycle { ignore_changes = [spec[0].replicas] }` keeps the value for creation and stops comparing it afterwards."
---

A **HorizontalPodAutoscaler (HPA)** continuously watches workload metrics such as CPU utilization and updates the target Deployment's `spec.replicas` as load changes. When your Terraform configuration also sets `replicas = 2` on `kubernetes_deployment_v1`, two controllers claim ownership of the same field. The moment traffic spikes and the HPA scales the app up to 4 or 6 pods, the next CI pipeline run reports "drift":

```text
  ~ spec {
      ~ replicas = "4" -> "2"
```

Every routine `terraform apply` — even an unrelated config tweak — then scales the service right back down to 2 pods, usually at the busiest point of the day.

## Narrowing ownership with `ignore_changes`

You still want Terraform to own the Deployment's container image, probes, labels, and resource requests, and you still want a brand-new Deployment to start at 2 replicas rather than 1. You only want Terraform to stop managing `spec.replicas` **after** creation.

Terraform's `lifecycle` meta-argument solves this with `ignore_changes`:

```hcl
resource "kubernetes_deployment_v1" "payments" {
  # ...
  spec {
    replicas = 2 # applied on initial create, ignored on later plans
    # ...
  }

  lifecycle {
    # `spec` is a single-element block list in the provider schema,
    # so nested attributes are addressed via spec[0].
    ignore_changes = [spec[0].replicas]
  }
}
```

With `ignore_changes = [spec[0].replicas]`, Terraform uses `replicas = 2` when creating the Deployment, then stops comparing that attribute during future plans and applies. The HPA becomes the sole owner of the live replica count.

An alternative is to omit `replicas` from the `spec` block altogether. Because `replicas` is optional and computed on `kubernetes_deployment_v1`, Terraform will not try to manage it — but a freshly created Deployment then starts at Kubernetes's default of 1 pod until the HPA adjusts it.

## Production hazards

Keep `ignore_changes` as narrow as possible. Writing `ignore_changes = all` or `ignore_changes = [spec]` silences the replica diff, but it also hides container image bumps, environment variable edits, and CPU/memory changes. Terraform will report "No changes" while your deployments silently stop rolling out.

> [!NOTE]
> The lab cluster has no metrics server, so the HPA will not scale pods automatically here. Running `oc scale deployment web -n {ws}-shop --replicas=4` writes the exact same `spec.replicas` field that the HPA controller updates in production.

## Do it

Your starter `main.tf` defines the `{ws}-shop` namespace, the `web` Deployment (`replicas = 2`), and an HPA targeting `web` (2 to 6 pods at 70% CPU).

1. Press **Run** to create the Deployment and HPA, then run `oc scale deployment web -n {ws}-shop --replicas=4` followed by `terraform plan` to watch Terraform try to reset `replicas` back to `2`.
2. Add a `lifecycle` block to `kubernetes_deployment_v1.web` so Terraform ignores changes to `spec[0].replicas` and nothing else.
3. Press **Run** and verify that scaling `web` to 4 leaves `terraform plan` clean while changing `var.image` still plans an update.
