---
title: The state is gone
summary: Adopt objects that already exist into a fresh state with `import` blocks, and generate configuration for one nobody wrote down.
kind: config
stage: failure
minutes: 12
concepts: [state-basics, import-blocks]
assumes: [state/surgery]
sources:
  - target/terraform/internal/configs/import.go#decodeImportBlock
  - target/terraform/internal/command/arguments/query.go
run: terraform init -input=false && terraform plan -input=false
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
    - oc create configmap synonyms -n $WS-search --from-literal=sofa=couch,settee --from-literal=tv=television
    - rm -f terraform.tfstate terraform.tfstate.backup
  clean: true
  remember:
    - {kind: namespace, name: "{ws}-search"}
    - {kind: configmap, namespace: "{ws}-search", name: settings}
commands:
  - terraform plan -generate-config-out=generated.tf
  - terraform apply -auto-approve
  - oc get configmap,serviceaccount -n {ws}-search
checks:
  - id: same-namespace
    type: k8s
    title: The namespace was adopted, not recreated
    kind: namespace
    name: "{ws}-search"
    same_uid: true
    hint: "An apply that creates `{ws}-search` fails (\"already exists\"), or worse, deletes and recreates it. Import it: `import { to = kubernetes_namespace_v1.search  id = \"${var.ws}-search\" }`."
  - id: same-settings
    type: k8s
    title: "`settings` was adopted, not recreated"
    kind: configmap
    namespace: "{ws}-search"
    name: settings
    same_uid: true
  - id: all-in-state
    type: state
    title: State holds the namespace, both ConfigMaps and the ServiceAccount
    where: {address: 'kubernetes_*'}
    count: 4
    hint: "Four objects exist. `terraform state list` should show four addresses."
  - id: synonyms
    type: state
    title: "`synonyms` is managed, with its real data"
    where: {type: kubernetes_config_map_v1, values: {'metadata[0].name': synonyms, 'data.tv': television}}
    hint: "Write a resource for it and an `import` block, or let `terraform plan -generate-config-out=generated.tf` write the resource for you, then tidy it."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Press Run first to see `terraform plan`: without a state file, Terraform plans to create every declared resource, which would fail because those objects already exist in the cluster."
  - "Add an `import` block for each object. For a namespace, `id` is the namespace name (`\"${var.ws}-search\"`); for namespaced Kubernetes objects, `id` is `\"<namespace>/<name>\"`."
  - "For `synonyms` (which has no `resource` block yet), add its `import` block and run `terraform plan -generate-config-out=generated.tf` to generate a starting resource block from the live ConfigMap, then trim noisy defaults before applying."
---

When a state file is lost — a wiped laptop, a deleted local file, or an accidental `state rm` — the cluster still holds your live objects and your `.tf` files still describe them, but the link between them is gone. On the next `terraform plan`, Terraform assumes nothing exists and plans to **create** everything from scratch. For uniquely named Kubernetes resources, applying fails with *"already exists"*; for other cloud resources, it can spin up duplicates.

Since Terraform 1.5, declarative **`import` blocks** let you adopt existing objects into state through the normal plan-and-apply workflow:

```hcl
# Cluster-scoped object (namespace): id is just the name
import {
  to = kubernetes_namespace_v1.payments
  id = "${var.ws}-payments"
}

# Namespaced object (ConfigMap, ServiceAccount, etc.): id is "namespace/name"
import {
  to = kubernetes_config_map_v1.limits
  id = "${var.ws}-payments/limits"
}
```

Each resource type defines its own `id` format in the provider's documentation under *Import*. Expressions such as `"${var.ws}-payments/limits"` are allowed in `id`. When you run `terraform plan`, Terraform shows `will be imported` alongside any attribute differences between your HCL and the live object — letting you catch mismatches before applying. Once applied, the object is recorded in state and the `import` block becomes a no-op that you can remove later.

What if an object exists in the cluster that nobody ever wrote into `.tf` files? Write only its `import` block (pointing `to` the address you want) and ask Terraform to generate the HCL from the live object:

```bash
# Writes a starting resource block for any import target missing from configuration
terraform plan -generate-config-out=generated.tf
```

> [!IMPORTANT]
> Generated configuration includes every attribute from the provider schema, including empty blocks and server defaults. Always inspect and trim `generated.tf` (or move the clean `resource` block into `main.tf` and delete `generated.tf`) so your plan shows pure imports with no unwanted updates. Never guess a live ConfigMap's data from memory — read it or generate it, or `apply` will overwrite it.

The older `terraform import ADDR ID` CLI command still exists, but it mutates state immediately with no plan preview and one object at a time. Prefer `import` blocks. (And to avoid losing state in the first place, move it to a remote backend — coming up shortly.)

## Do it

The local state file for `{ws}-search` is gone, but four objects are running in the cluster: namespace `{ws}-search`, ConfigMap `settings`, ServiceAccount `indexer`, and an undocumented ConfigMap `synonyms`.

1. Press **Run** (which runs `terraform plan`) to observe Terraform trying to create the three declared resources.
2. Add `import` blocks in `main.tf` for all four objects.
3. Bring `synonyms` under management using `terraform plan -generate-config-out=generated.tf` (or by inspecting it with `oc get configmap synonyms -n $WS-search -o yaml` and writing its `resource` block), then clean up any extraneous attributes.
4. Verify that `terraform plan` shows four imports and zero creates, updates, or destroys, then run `terraform apply` from the console.

