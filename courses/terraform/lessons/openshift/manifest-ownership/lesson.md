---
title: "`kubernetes_manifest` and field managers"
summary: Adopt a hand-made Route with an import block, then resolve the server-side apply conflict with the tool that last changed it.
kind: config
stage: failure
minutes: 12
concepts: [manifest-field-ownership, typed-vs-manifest]
assumes: [openshift/provider-auth]
sources:
  - target/terraform-provider-kubernetes/manifest/provider/apply.go:105
  - target/terraform-provider-kubernetes/manifest/provider/import.go:175
  - target/terraform-provider-kubernetes/docs/resources/manifest.md
setup:
  run:
    - oc create namespace $WS-shop
    - oc create route edge web --service=web --port=8080 -n $WS-shop
    - oc annotate route web -n $WS-shop haproxy.router.openshift.io/timeout=5s
  remember:
    - {kind: route, namespace: "{ws}-shop", name: web}
commands:
  - oc get route web -n {ws}-shop -o yaml --show-managed-fields
  - terraform plan
checks:
  - id: adopted
    type: state
    title: Terraform manages the Route
    where: {address: kubernetes_manifest.route}
    hint: "`kubernetes_manifest` won't create over an object that exists. Adopt it: `import { to = kubernetes_manifest.route  id = \"apiVersion=route.openshift.io/v1,kind=Route,namespace=...,name=web\" }`."
  - id: same
    type: k8s
    title: It's the same Route, with the new timeout
    kind: route
    namespace: "{ws}-shop"
    name: web
    same_uid: true
    expect: {'metadata.annotations["haproxy.router.openshift.io/timeout"]': 30s, spec.tls.termination: edge}
    hint: "Still `5s` after an apply that failed with a conflict? `oc annotate` (field manager `kubectl-annotate`) owns that annotation; take it over on purpose with `field_manager { force_conflicts = true }`."
  - id: owner
    type: probe
    title: Terraform now owns the timeout annotation
    run: |
      oc get route web -n $WS-shop -o json --show-managed-fields | jq -r '.metadata.managedFields[] | "\(.manager)\t\(.fieldsV1."f:metadata"."f:annotations" // {} | keys | join(","))"'
      oc get route web -n $WS-shop -o json --show-managed-fields | jq -e '.metadata.managedFields[] | select(.manager == "Terraform") | .fieldsV1."f:metadata"."f:annotations"."f:haproxy.router.openshift.io/timeout"' >/dev/null
    fail: The Terraform field manager doesn't own the timeout annotation.
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "The first error: *Cannot create resource that already exists*. Adopt the Route with an `import` block."
  - "The next one: *Apply failed with 1 conflict: conflict with \"kubectl-annotate\"*. Server-side apply refuses to take a field another manager set, unless told to. Run the first command to see who owns what."
  - "`field_manager { force_conflicts = true }` takes the field over. Only do it when Terraform should own it from now on."
---

Unlike typed resources such as `kubernetes_deployment_v1`, `kubernetes_manifest` can manage any Kubernetes or OpenShift API object — including OpenShift `Route`s and custom resources — by talking to the API server with **Server-Side Apply (SSA)**.

With SSA, Terraform does not overwrite the entire object. It sends only the fields declared in your `manifest`, and the API server records **per-field ownership** in `metadata.managedFields`. Every client gets a field manager name: Terraform uses `Terraform`, `oc create` uses `oc`, `oc annotate` uses `kubectl-annotate`, and cluster controllers record their own names.

When Terraform tries to change a field owned by a different manager, the API server refuses the write:

```text
Apply failed with 1 conflict: conflict with "kubectl-annotate" using
route.openshift.io/v1: .metadata.annotations.haproxy.router.openshift.io/timeout
```

That refusal is a safety net: another tool or person set that value, so Kubernetes asks you to decide who owns it going forward.

## Adopting an object and taking field ownership

Bringing a live, hand-created object under `kubernetes_manifest` involves three mechanisms:

1. **Adopt without deleting (`import`)**: `kubernetes_manifest` refuses to create over an object that already exists. Use an `import` block with the provider's four-part ID (`apiVersion`, `kind`, `namespace`, `name`) so Terraform imports the existing object in place instead of replacing it.
2. **Transfer conflicting fields (`field_manager`)**: Setting `force_conflicts = true` transfers ownership of conflicting fields from the previous manager to `Terraform`.
3. **Ignore server-populated fields (`computed_fields`)**: Lists field paths that the API server or an OpenShift controller fills in after apply — such as a Route's auto-generated `spec.host` — so Terraform does not flag them as drift.

```hcl
import {
  to = kubernetes_manifest.payments_route
  id = "apiVersion=route.openshift.io/v1,kind=Route,namespace=${local.namespace},name=payments"
}

resource "kubernetes_manifest" "payments_route" {
  manifest = {
    # ... Route manifest without spec.host ...
  }

  field_manager {
    force_conflicts = true # claim fields previously set by oc/kubectl
  }

  # Keep the two defaults alongside any router-populated paths.
  computed_fields = ["metadata.annotations", "metadata.labels", "spec.host"]
}
```

## Gotchas

- **`computed_fields` replaces its defaults**: By default, `kubernetes_manifest` treats `metadata.annotations` and `metadata.labels` as computed. If you set `computed_fields = ["spec.host"]` alone, you drop those defaults and server-added annotations will suddenly appear as drift.
- **Only force conflicts when Terraform should win**: If a cluster controller continuously reconciles a field, forcing conflicts starts an endless tug-of-war. Omit controller-owned fields from `manifest` instead.
- **Plan-time API access**: `kubernetes_manifest` fetches the kind's OpenAPI schema from the API server *during `terraform plan`*, not just at apply time.

## Do it

Setup has already created the `web` Route in `{ws}-shop` with `oc create route` and set `haproxy.router.openshift.io/timeout=5s` with `oc annotate`. Your starter `main.tf` declares `kubernetes_manifest.route` with a `30s` timeout.

1. Run `oc get route web -n {ws}-shop -o yaml --show-managed-fields` to see which field managers currently own the Route's fields, then press **Run** to observe the *already exists* error.
2. Add an `import` block for `kubernetes_manifest.route` so Terraform adopts the live Route without deleting it.
3. Add `field_manager { force_conflicts = true }` to take ownership of the timeout annotation from `kubectl-annotate`, and configure `computed_fields` so `spec.host` does not cause drift.
4. Press **Run**, then run `terraform plan` to confirm the plan is clean and `Terraform` owns the timeout annotation.
