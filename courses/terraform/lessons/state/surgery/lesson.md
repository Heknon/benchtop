---
title: "Inside the state: `list`, `show`, `mv`, `rm`"
summary: Read what the state records, then rename one resource and stop managing another without touching either object in the cluster.
kind: task
stage: failure
minutes: 12
concepts: [state-basics, state-surgery]
assumes: [core/first-apply, openshift/project-annotations]
sources:
  - target/terraform/internal/states/statefile/file.go:23
  - target/terraform/internal/command/state_mv.go#StateMvCommand
  - target/terraform/internal/command/state_rm.go#StateRmCommand
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
  clean: true
  remember:
    - {kind: configmap, namespace: "{ws}-shop", name: app-config}
    - {kind: configmap, namespace: "{ws}-shop", name: legacy-flags}
commands:
  - terraform plan
  - terraform state list
  - terraform state show kubernetes_config_map_v1.cfg
checks:
  - id: kept-config
    type: k8s
    title: "`app-config` is the same object as before"
    kind: configmap
    namespace: "{ws}-shop"
    name: app-config
    same_uid: true
    hint: "Rename the address in state: `terraform state mv kubernetes_config_map_v1.cfg kubernetes_config_map_v1.settings`."
  - id: kept-flags
    type: k8s
    title: "`legacy-flags` still exists, untouched"
    kind: configmap
    namespace: "{ws}-shop"
    name: legacy-flags
    same_uid: true
    hint: "Another configuration owns it now. Forget it here without deleting it: `terraform state rm kubernetes_config_map_v1.legacy_flags`."
  - id: forgotten
    type: state
    title: This state no longer tracks `legacy-flags`
    where: {address: kubernetes_config_map_v1.legacy_flags}
    absent: true
  - id: looked
    type: console
    title: You read the state before changing it
    regex: terraform state (mv|rm)
    before: terraform (state (list|show)|plan|show)
    hint_order: Look before you cut. Run `terraform state list` or `terraform plan` before `state mv` or `state rm`.
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Start by inspecting before changing anything: run `terraform plan` to see what Terraform wants to destroy/create, and `terraform state list` to see the exact addresses currently recorded in state."
  - "`terraform state show <address>` prints the recorded attributes for one resource so you can verify which live ConfigMap an address points to."
  - "`terraform state mv <from> <to>` renames an address in state and `terraform state rm <address>` stops tracking an address. Neither touches the cluster, and Terraform writes a backup to `terraform.tfstate.backup`."
---

Terraform works by comparing three things: your **configuration** (`.tf` files), the **state** (`terraform.tfstate`), and the **real world** (live objects in OpenShift). The state is Terraform's ledger mapping each HCL resource address — such as `kubernetes_config_map_v1.cfg` — to the real object's ID and last-known attributes.

Terraform matches resources **by HCL address, not by Kubernetes name**. If you rename a resource block in code, Terraform does not recognize that it points to the same ConfigMap in `{ws}-shop`. Instead, it sees two unrelated actions: destroy the old address and create the new one. Likewise, deleting a resource block from code tells Terraform to destroy the live object on the next apply.

When you need to inspect or repair that ledger directly, use the `terraform state` subcommands. None of them modify objects in the cluster — they only read or rewrite the state file (saving a copy to `terraform.tfstate.backup` first):

| Command | What it does | Touches the cluster? |
|---|---|---|
| `terraform state list` | Lists every resource address tracked in state | No |
| `terraform state show ADDR` | Prints one tracked object's recorded attributes | No |
| `terraform state mv FROM TO` | Renames a resource address (or moves it into/out of a module) | No |
| `terraform state rm ADDR` | Removes an address from state without deleting the live object | No |

A typical inspection and repair sequence looks like this:

```bash
# 1. Inspect what is currently tracked and verify which live object it points to
terraform state list
terraform state show kubernetes_config_map_v1.billing_old

# 2. Rename an address in state to match a refactored resource block
terraform state mv kubernetes_config_map_v1.billing_old kubernetes_config_map_v1.billing_config

# 3. Stop managing an object that another team's configuration now owns
terraform state rm kubernetes_config_map_v1.shared_cache
```

> [!WARNING]
> Always inspect with `terraform plan` or `terraform state list` before running `state mv` or `state rm`, and never run `terraform apply` before finishing state surgery — applying first will delete live objects. Also never leave two Terraform states managing the same cluster object: each apply will silently overwrite the other's changes.

For shared repositories, prefer declarative `moved` and `removed` blocks (covered later in this track) because they are reviewed in pull requests and applied consistently. The `state` CLI commands remain essential for inspecting state and performing one-off repairs.

## Do it

Your workspace already has namespace `{ws}-shop` and two live ConfigMaps (`app-config` and `legacy-flags`) recorded in state under their old names. A teammate refactored `main.tf` — renaming `cfg` to `settings` and dropping `legacy_flags` because the checkout team now manages it — but has not applied yet.

1. Run `terraform plan` and `terraform state list` (and optionally `terraform state show`) to inspect what state currently holds and what an apply would destroy.
2. Rename `cfg` to `settings` in state with `terraform state mv`.
3. Forget `legacy_flags` from state with `terraform state rm` so the live ConfigMap stays intact for the checkout team.
4. Run `terraform plan` to confirm zero changes without deleting or recreating either ConfigMap.

