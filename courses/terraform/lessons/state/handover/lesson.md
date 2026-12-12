---
title: Hand a project over without deleting it
summary: Stop managing a namespace and its contents with a reviewed `removed` block, so the objects survive and another configuration can adopt them.
kind: config
stage: failure
minutes: 8
concepts: [removed-blocks]
assumes: [state/surgery]
sources:
  - target/terraform/internal/configs/removed.go#decodeRemovedBlock
run: terraform plan -input=false
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
  clean: true
  remember:
    - {kind: namespace, name: "{ws}-analytics"}
    - {kind: configmap, namespace: "{ws}-analytics", name: dashboards}
commands:
  - terraform apply -auto-approve
  - terraform state list
checks:
  - id: namespace-kept
    type: k8s
    title: "`{ws}-analytics` still exists, the same namespace"
    kind: namespace
    name: "{ws}-analytics"
    same_uid: true
    hint: "Deleting the block makes the next apply destroy the namespace, and everything in it. Use `removed { from = ...  lifecycle { destroy = false } }`."
  - id: configmap-kept
    type: k8s
    title: "`dashboards` still exists"
    kind: configmap
    namespace: "{ws}-analytics"
    name: dashboards
    same_uid: true
    hint: "Each handed-over resource needs its own `removed` block. One you leave out of both the code and the `removed` blocks is planned for destruction."
  - id: forgotten
    type: state
    title: This state no longer holds either
    where: {address: '*analytics*'}
    absent: true
    hint: Apply, once the plan says the objects will be removed from state and not destroyed.
  - id: dashboards-forgotten
    type: state
    title: "`dashboards` is out of state too"
    where: {address: kubernetes_config_map_v1.dashboards}
    absent: true
  - id: in-code
    type: files
    title: The handover is in code, for review
    path: main.tf
    regex: 'removed\s*\{'
    fail: "`terraform state rm` would work, but nobody reviews it, and a teammate with an older checkout would recreate the objects. Write `removed` blocks."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Delete both the `analytics` namespace and `dashboards` ConfigMap `resource` blocks, and replace each with a `removed` block — keeping a `resource` block alongside a `removed` block for the same address is an error."
  - "Each `removed` block targets one address with `from = <resource_address>` and sets `lifecycle { destroy = false }` so Terraform forgets it without deleting the live object."
  - "Removing the namespace from state does not cover the ConfigMap inside it: write one `removed` block for `kubernetes_namespace_v1.analytics` and a second for `kubernetes_config_map_v1.dashboards`, then apply from the console."
---

Handing an infrastructure component to another team — moving a namespace to a new repository or retiring a resource from Terraform while keeping it alive — has a sharp edge. Simply deleting a `resource` block from `.tf` files tells Terraform to **destroy** the live object on the next apply. Destroying a Kubernetes namespace cascades and wipes out every workload, ConfigMap, and Secret inside it.

Since Terraform 1.7, a **`removed` block** lets you separate *stopping management* from *destroying the object*. Delete the `resource` block from your configuration and replace it with a `removed` block:

```hcl
removed {
  from = kubernetes_namespace_v1.legacy

  lifecycle {
    destroy = false # Forget from state; leave the live namespace untouched
  }
}
```

When you plan this change, Terraform prints that the resource `will no longer be managed by Terraform` and `will not be destroyed`. After you apply, the address is gone from state while the live object remains untouched in the cluster — ready for the receiving team to adopt with an `import` block. (If you omit `destroy = false`, it defaults to `destroy = true`, which explicitly destroys the resource while keeping the removal visible in code.)

Why use `removed` blocks instead of `terraform state rm`? In a shared repository, `state rm` is an out-of-band CLI command: nobody reviews it in a pull request, and if CI or a teammate runs an apply against a branch where the `resource` block was deleted before `state rm` ran, Terraform plans a live destroy. A `removed` block lives in Git, appears in the reviewed plan, and behaves identically in every workspace and pipeline.

> [!CAUTION]
> Terraform tracks every resource address independently. Removing a namespace with a `removed` block does **not** automatically remove ConfigMaps or other objects inside that namespace. If you delete a child `resource` block without giving it its own `removed` block (`destroy = false`), Terraform will plan to destroy that child object.

## Do it

Your workspace currently manages `{ws}-shop`, `{ws}-analytics`, and the `dashboards` ConfigMap inside `{ws}-analytics`. The data team is taking over analytics tomorrow.

1. Keep `kubernetes_namespace_v1.shop` in `main.tf` untouched.
2. Delete the `resource` blocks for `kubernetes_namespace_v1.analytics` and `kubernetes_config_map_v1.dashboards`, and add a `removed` block with `lifecycle { destroy = false }` for each one.
3. Press **Run** (`terraform plan`) and verify that both analytics resources will be forgotten from state with zero destroys.
4. Run `terraform apply` from the console, then confirm with `terraform state list` and `terraform plan` that only `{ws}-shop` remains in state and the plan is clean.

