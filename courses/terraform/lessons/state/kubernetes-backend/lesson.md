---
title: State in the cluster
summary: Move local state into a Kubernetes Secret with the kubernetes backend, passing the namespace at init time because backends can't read variables.
kind: config
stage: happy
minutes: 10
concepts: [remote-state]
assumes: [state/surgery]
sources:
  - target/terraform/internal/backend/remote-state/kubernetes/backend.go:56
run: terraform plan -input=false
setup:
  run:
    - oc create namespace $WS-state
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
  clean: true
  remember:
    - {kind: configmap, namespace: "{ws}-shop", name: shop}
commands:
  - terraform init -migrate-state -backend-config="namespace=$WS-state"
  - oc get secrets,leases -n {ws}-state
  - terraform state list
checks:
  - id: secret
    type: k8s
    title: "State is in Secret `tfstate-default-shop` in `{ws}-state`"
    kind: secret
    namespace: "{ws}-state"
    name: tfstate-default-shop
    hint: "Add `backend \"kubernetes\" { secret_suffix = \"shop\" }` inside `terraform { }`, then `terraform init -migrate-state -backend-config=\"namespace=$WS-state\"`."
  - id: remote-state
    type: probe
    title: "`terraform state list` reads the remote state"
    run: terraform state list | grep -qx kubernetes_config_map_v1.shop
    fail: "`terraform state list` doesn't show `kubernetes_config_map_v1.shop`. Did `init -migrate-state` copy the existing state?"
  - id: no-local
    type: probe
    title: No resources left in a local state file
    run: "test ! -s terraform.tfstate || ! grep -q 'kubernetes_config_map_v1' terraform.tfstate"
    fail: "`terraform.tfstate` still holds resources. Migrate it with `init -migrate-state`; don't just switch backends."
  - id: same-object
    type: k8s
    title: The ConfigMap wasn't recreated
    kind: configmap
    namespace: "{ws}-shop"
    name: shop
    same_uid: true
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Place `backend \"kubernetes\" { secret_suffix = \"shop\" }` inside the top-level `terraform { }` block (only one `backend` block is allowed per root module)."
  - "Backend blocks cannot reference variables (`namespace = \"${var.ws}-state\"` fails at init). Omit `namespace` from HCL and pass it with `-backend-config=\"namespace=$WS-state\"`."
  - "Run `terraform init -migrate-state -force-copy -backend-config=\"namespace=$WS-state\"` so Terraform copies the existing local state into the Secret (using `-reconfigure` would leave local state behind and start empty)."
---

A local `terraform.tfstate` file only works for one engineer on one machine. As soon as a team or CI pipeline shares a configuration, state must be:

- **shared**, so every engineer and pipeline plans against the same source of truth;
- **locked**, so two concurrent applies cannot overwrite each other and corrupt state;
- **off laptops**, backed up and protected by access control.

A **backend** moves state storage out of the local directory. On OpenShift and Kubernetes, teams often use the built-in `kubernetes` backend: Terraform stores the state JSON inside a Kubernetes **Secret** named `tfstate-<workspace>-<secret_suffix>` (so `default` workspace with suffix `payments` becomes `tfstate-default-payments`) and coordinates state locking using a Kubernetes **Lease** (`lock-tfstate-<workspace>-<secret_suffix>`).

```hcl
terraform {
  backend "kubernetes" {
    secret_suffix = "payments" # Stored in Secret tfstate-<workspace>-payments
  }
}
```

Because `terraform init` configures the backend *before* Terraform loads input variables or locals, **you cannot use `var.*` inside a `backend` block**. Environment-specific settings such as `namespace` are supplied at init time through **partial configuration**:

```bash
# Supply per-environment backend settings via flags (or -backend-config=backend/prod.hcl)
terraform init -migrate-state -force-copy -backend-config="namespace=kestrel-state"
```

When switching an existing workspace from local state to a remote backend, the flag you pass to `init` matters:

- `-migrate-state` copies the existing state into the new backend and clears the local file so nothing is orphaned or recreated. Add `-force-copy` in non-interactive shells to auto-approve the copy prompt.
- `-reconfigure` skips migration and starts with an empty remote state — causing the next plan to try recreating every live object.

> [!WARNING]
> Terraform state stores resource attributes in plaintext (gzipped and base64-encoded inside the Kubernetes Secret, not encrypted by Terraform). Anyone who can read Secrets in the state namespace can read passwords, tokens, and private keys stored in state. Restrict RBAC on the state namespace like a vault.

## Do it

Your workspace already has namespace `{ws}-state` ready for state storage, and namespace `{ws}-shop` plus ConfigMap `shop` currently tracked in local `terraform.tfstate`.

1. Inspect `main.tf` and run `terraform state list` to see the resources currently held in local state.
2. Add a `backend "kubernetes"` block with `secret_suffix = "shop"` inside `terraform { }` in `main.tf` (leaving `namespace` out).
3. Migrate state from the console with `terraform init -migrate-state -force-copy -backend-config="namespace=$WS-state"`.
4. Verify with `oc get secrets -n $WS-state`, `terraform state list`, and `terraform plan` that `tfstate-default-shop` holds the state, no resources remain in local `terraform.tfstate`, and the plan is clean without recreating `shop`.

