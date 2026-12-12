---
title: One module, two environments
summary: Turn a copied staging config into a module with inputs, and call it from separate staging and prod root configurations, each with its own state.
kind: config
stage: happy
minutes: 12
concepts: [modules, workspaces]
assumes: [core/modules]
file: modules/app/main.tf
sources:
  - target/terraform/internal/configs/module_merge.go
  - target/terraform/internal/command/workspace_select.go#WorkspaceSelectCommand
run: |
  for env in staging prod; do
    echo "== envs/$env"
    (cd envs/$env && terraform init -input=false -no-color >/dev/null && terraform apply -auto-approve -input=false -no-color) || exit 1
  done
commands:
  - terraform -chdir=envs/prod plan
  - terraform -chdir=envs/staging state list
  - oc get deployments -A -l app=web
checks:
  - id: staging
    type: k8s
    title: Staging runs one replica of 2.0
    kind: deployment
    namespace: "{ws}-staging-shop"
    name: web
    expect: {spec.replicas: 1, 'spec.template.spec.containers[0].image': "localhost/kestrel/web:2.0"}
  - id: prod
    type: k8s
    title: Prod runs three replicas of 1.1
    kind: deployment
    namespace: "{ws}-prod-shop"
    name: web
    expect: {spec.replicas: 3, 'spec.template.spec.containers[0].image': "localhost/kestrel/web:1.1"}
    hint: "`envs/prod/main.tf` needs a `module \"app\"` block with `source = \"../../modules/app\"` and prod's values."
  - id: separate
    type: probe
    title: Each environment has its own state, holding only the module
    run: |
      for env in staging prod; do
        f=envs/$env/terraform.tfstate
        [ -s "$f" ] || { echo "no state in envs/$env"; exit 1; }
        echo "$env: $(jq -r '[.resources[] | (.module // "root") + "." + .type] | unique | join(" ")' $f)"
        jq -e '[.resources[] | select((.module // "") != "module.app")] | length == 0' $f >/dev/null || exit 1
      done
    fail: An environment's state holds resources outside `module.app`. Keep the resources in the module and the environments thin.
  - id: clean
    type: probe
    title: Both environments plan clean
    run: |
      for env in staging prod; do
        terraform -chdir=envs/$env plan -input=false -no-color -detailed-exitcode >/dev/null || { echo "envs/$env has changes"; exit 1; }
      done
hints:
  - "Start in this file: replace the hard-coded `staging`, `1` and `2.0` with `var.env`, `var.replicas` and `var.image_tag`."
  - "Then `envs/staging/main.tf` passes `env = \"staging\"`, `replicas = 1`, `image_tag = \"2.0\"`, and `envs/prod/main.tf` gets the same block with prod's values."
  - "Each `envs/*` directory is a root configuration: its own `terraform init`, its own state, its own provider settings."
---

Staging and production should run the exact same Kubernetes resource topology, differing only in a handful of parameters such as namespace name, replica count, and image tag. Copying `.tf` files between directories quickly causes drift where production stops matching what staging tested.

The standard Terraform layout separates **what is shared** from **what varies per environment**:

```text
modules/app/main.tf     # reusable child module: all resources + input variables
envs/staging/main.tf    # root config: provider + module "app" { ... staging values }
envs/prod/main.tf       # root config: provider + module "app" { ... prod values }
```

Each directory under `envs/` is an independent **root configuration** with its own `terraform init` and its own state file. A broken staging apply cannot touch production's state, and production can point at a different cluster, use stricter credentials, and require manual approval in CI — while the shared module guarantees both environments deploy the same shape of infrastructure.

## Parameterizing the module and keeping roots thin

A child module declares inputs with `variable` blocks and avoids hardcoding environment-specific values. Each root configuration then passes only the values for its environment:

```hcl
# modules/payments/main.tf
variable "env"       { type = string }
variable "replicas"  { type = number }
variable "image_tag" { type = string }

resource "kubernetes_namespace_v1" "payments" {
  metadata {
    name = "${var.ws}-${var.env}-payments"
  }
}
# Deployment uses replicas = var.replicas and image = "localhost/kestrel/payments:${var.image_tag}"
```

```hcl
# envs/prod/main.tf
module "payments" {
  source    = "../../modules/payments"
  ws        = var.ws
  env       = "prod"
  replicas  = 3
  image_tag = "1.1"
}
```

## Directory-per-environment versus CLI workspaces

Terraform also offers **CLI workspaces** (`terraform workspace new prod`, `terraform workspace select staging`): one directory sharing the same code, backend, and provider configuration across multiple states. With the `kubernetes` backend, each workspace is stored as a separate Secret (`tfstate-<workspace>-<suffix>`).

CLI workspaces fit short-lived, identical environments — such as one preview stack per pull request. For staging and production, they are a common hazard: the active environment is a hidden CLI setting rather than a directory path in Git, and it is easy to apply staging variables against the `prod` workspace by mistake. Separate `envs/*` root directories make the target environment explicit in code and CI pipelines.

## Production hazards

- **Keep `envs/*` thin**: Resist adding one-off resources directly inside `envs/prod/main.tf`. Once prod owns resources outside the shared module, staging is no longer testing production's real configuration.
- **Check every hardcoded name**: Leaving `"${var.ws}-staging-shop"` hardcoded inside a shared module causes both root states to fight over the same namespace.

## Do it

You start in `modules/app/main.tf`, which was copied from staging with hardcoded `staging`, `1` replica, and tag `2.0`. The file tree also contains `envs/staging/main.tf` (which calls `module "app"`) and `envs/prod/main.tf` (provider block only).

1. In `modules/app/main.tf`, add `env`, `replicas`, and `image_tag` input variables and replace the hardcoded namespace, replica count, and image tag with them.
2. In `envs/staging/main.tf`, pass `env = "staging"`, `replicas = 1`, and `image_tag = "2.0"` into `module "app"`.
3. In `envs/prod/main.tf`, add a `module "app"` block referencing `../../modules/app` with `ws = var.ws`, `env = "prod"`, `replicas = 3`, and `image_tag = "1.1"`.
4. Press **Run** to apply staging and prod in sequence, then inspect `terraform -chdir=envs/staging state list` and `oc get deployments -A -l app=web`.
