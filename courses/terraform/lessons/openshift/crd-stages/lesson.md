---
title: A CRD and its resources
summary: Apply a CustomResourceDefinition and the resources of its kind from two configurations, because kubernetes_manifest needs the kind to exist at plan time.
kind: config
stage: failure
minutes: 10
concepts: [manifest-plan-time, operators-crds]
assumes: [openshift/manifest-ownership]
sources:
  - target/terraform-provider-kubernetes/manifest/provider/plan.go
  - target/terraform-provider-kubernetes/docs/resources/manifest.md
run: |
  (cd crds && terraform init -input=false -no-color && terraform apply -auto-approve -input=false -no-color)
  terraform init -input=false -no-color && terraform apply -auto-approve -input=false -no-color
commands:
  - terraform plan
  - oc get crd promotions.{ws}.lab.example
  - oc get promotions.{ws}.lab.example -n {ws}-shop
checks:
  - id: crd
    type: k8s
    title: The Promotion CRD is installed
    kind: customresourcedefinition
    name: "promotions.{ws}.lab.example"
    expect: {status.acceptedNames.kind: Promotion}
  - id: crd-separate
    type: probe
    title: The CRD is managed by the crds/ configuration
    run: |
      jq -e '[.resources[]? | select(.type == "kubernetes_manifest")] | length > 0' crds/terraform.tfstate >/dev/null &&
        echo "crds/ manages: $(jq -r '[.resources[] | .type + "." + .name] | join(" ")' crds/terraform.tfstate)"
    fail: "`crds/` has no CRD in its state. Move the CRD resource into `crds/main.tf`; the Run button applies that configuration first."
  - id: promotions
    type: k8s
    title: Both promotions exist
    kind: "promotions.{ws}.lab.example"
    namespace: "{ws}-shop"
    count: 2
  - id: no-crd-here
    type: state
    title: The main configuration doesn't also own the CRD
    where: {address: kubernetes_manifest.crd}
    absent: true
    hint: Remove the CRD from `main.tf` once `crds/` owns it. One object, one owner.
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Read the plan error: *API did not recognize GroupVersionKind from manifest (CRD may not be installed)*. `kubernetes_manifest` asks the API server for the kind's schema at plan time, and the CRD doesn't exist yet."
  - "`depends_on` doesn't help: ordering only applies at apply time, and this fails while planning."
  - "Move the CRD resource into `crds/main.tf`, unchanged. The Run button applies `crds/` first, then the main configuration."
---

A **CustomResourceDefinition (CRD)** extends the Kubernetes API server with a new resource kind — such as a `Promotion` managed by an operator. Naturally, you might define the CRD and its custom resources in the same `main.tf`. When you try to plan that configuration on a cluster where the CRD is not yet installed, Terraform fails before creating anything:

```text
API did not recognize GroupVersionKind from manifest (CRD may not be installed)
```

## Why `kubernetes_manifest` fails at plan time

Typed resources like `kubernetes_namespace_v1` ship with their schema compiled into the provider binary. `kubernetes_manifest` can represent *any* API kind, so it has no built-in schema — instead, it asks the API server for the kind's OpenAPI schema **during `terraform plan`**.

Because Terraform must plan every resource in a configuration before it applies any of them, `kubernetes_manifest.promotion` asks the API server for the `Promotion` schema while `kubernetes_manifest.crd` is still only planned. The API server has never heard of `Promotion`, and planning aborts.

Adding `depends_on = [kubernetes_manifest.crd]` does not help: `depends_on` controls **apply-time** ordering, and this failure happens earlier, at **plan time**.

## Splitting into two stages

The production pattern for CRDs and operators is **two separate root configurations**, each with its own directory and state file, run sequentially by your pipeline:

```text
crds/
  main.tf   # Stage 1: installs CRDs (and operator subscriptions)
main.tf     # Stage 2: plans and applies custom resources of those kinds
```

Because Stage 1 finishes its `terraform apply` before Stage 2 runs `terraform plan`, the CRD is already registered on the API server when Stage 2 looks up its schema:

```hcl
# Stage 1 (crds/main.tf) — independent root with its own locals and state
locals {
  group = "${var.ws}.lab.example"
}

resource "kubernetes_manifest" "crd" {
  manifest = {
    apiVersion = "apiextensions.k8s.io/v1"
    kind       = "CustomResourceDefinition"
    metadata   = { name = "promotions.${local.group}" }
    # ...
  }
}
```

## Gotchas

- **Separate roots do not share `locals`**: `crds/main.tf` is its own root module, so any `locals` block referenced by the moved resource (such as `local.group`) must also be declared there.
- **One owner per object**: Delete `kubernetes_manifest.crd` from `main.tf` once `crds/main.tf` owns it. Keeping the CRD in both configurations puts two state files in conflict over the same cluster-scoped object.
- **Avoid `-target` workarounds**: Running `terraform apply -target=kubernetes_manifest.crd` followed by a full apply gets past the error once, but it breaks unattended automation every time you bootstrap a new cluster.

## Do it

Your starter `main.tf` defines both `kubernetes_manifest.crd` and `kubernetes_manifest.promotion` (two promotions in `{ws}-shop`). The workspace also includes `crds/main.tf`, which the **Run** button applies before `main.tf`.

1. Run `terraform plan` to observe the plan-time *GroupVersionKind* error.
2. Move `kubernetes_manifest.crd` — and the `locals` definition it uses — into `crds/main.tf`, and remove `kubernetes_manifest.crd` from `main.tf`.
3. Press **Run** so Stage 1 installs the CRD and Stage 2 creates both `Promotion` resources, then check them with `oc get crd promotions.{ws}.lab.example` and `oc get promotions.{ws}.lab.example -n {ws}-shop`.
