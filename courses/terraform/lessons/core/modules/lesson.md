---
title: Extract a module
summary: Turn copy-pasted resources into a module called once per team, and move the existing objects into it without replacing any of them.
kind: config
stage: happy
minutes: 12
concepts: [modules, module-sources, moved-blocks]
assumes: [core/variables, core/count-shift]
sources:
  - target/terraform/internal/configs/module_merge.go
  - target/terraform/internal/addrs/module_package.go
run: terraform init -input=false && terraform plan -input=false
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
    - cp out/shop.env .lab/shop.orig && cp out/payments.env .lab/payments.orig
  clean: true
commands:
  - terraform state list
  - terraform apply -auto-approve
checks:
  - id: in-module
    type: state
    title: Both teams live under `module.team[...]`
    where: {address: 'module.team["*"].random_password.db'}
    count: 2
    hint: "Call the module with `for_each = toset([\"shop\", \"payments\"])`; state addresses become `module.team[\"shop\"].random_password.db`."
  - id: root-empty
    type: state
    title: No team resources are left in the root module
    where: {address: '*_db'}
    absent: true
    hint: "`random_password.shop_db` is still in state. A `moved` block takes it into the module: `moved { from = random_password.shop_db  to = module.team[\"shop\"].random_password.db }`."
  - id: passwords-kept
    type: probe
    title: Both teams keep their passwords
    run: cmp -s out/shop.env ../shop.orig && cmp -s out/payments.env ../payments.orig
    fail: A team's env file changed, so a password was replaced. Reset, and apply only when the plan shows moves and no replacements.
  - id: output
    type: outputs
    title: "`env_files` lists each team's file"
    keys: {env_files: [payments, shop]}
    hint: "Give the module an output `env_file`, then in the root: `output \"env_files\" { value = { for k, m in module.team : k => m.env_file } }`."
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "Create `modules/team/main.tf` with `variable \"name\"`, `variable \"dir\"`, `resource \"random_password\" \"db\"`, `resource \"local_file\" \"env\"`, and `output \"env_file\"`."
  - "Pass `dir = \"${path.module}/out\"` into the module from root `main.tf`. Inside `modules/team/`, `path.module` resolves to `modules/team`, which would change the filename and force a replacement."
  - "Add four `moved` blocks in root `main.tf`—two for `shop` (`shop_db`, `shop_env`) and two for `payments` (`payments_db`, `payments_env`)—and run `terraform apply -auto-approve` in the console only when the plan shows 0 replacements."
---

When you copy the same group of resources for a second team, extract a **module**.
A module is simply a directory of `.tf` files that defines inputs (`variable`),
manages internal resources, and exposes selected values (`output`). Callers can
only read a module's outputs, never its internal resources directly—that boundary
lets you refactor internals safely later.

## Anatomy of a child module and its caller

A child module in `modules/service/main.tf` looks just like a root configuration:

```hcl
# modules/service/main.tf
variable "name" { type = string }
variable "dir"  { type = string }

resource "random_password" "token" {
  length  = 20
  special = false
}

resource "local_file" "env" {
  filename = "${var.dir}/${var.name}.env"
  content  = "SERVICE=${var.name}\nTOKEN=${random_password.token.result}\n"
}

output "env_file" {
  value = local_file.env.filename
}
```

The root module calls it with `for_each`, collects its outputs with a `for`
expression, and uses `moved` blocks so existing resources migrate into the module
without being destroyed and recreated:

```hcl
# main.tf (root module)
module "service" {
  source   = "./modules/service"
  for_each = toset(["shop", "payments"])

  name = each.key
  dir  = "${path.module}/out"
}

output "env_files" {
  value = { for k, m in module.service : k => m.env_file }
}

moved {
  from = random_password.shop_token
  to   = module.service["shop"].random_password.token
}
```

## Module sources and `terraform init`

A local path (`./modules/team`) lives in the same repository and needs no version.
Shared modules come from a Git URL pinned to a tag
(`source = "git::https://git.kestrel.internal/platform/modules.git//team?ref=v1.4.0"`)
or a registry with `version = "~> 1.4"`. Always pin shared modules so an upstream
commit cannot silently alter your next plan. Whenever you add or change a `module`
block's `source`, run `terraform init` so Terraform registers it in
`.terraform/modules`.

> [!WARNING]
> Every module has its own `path.module`. Inside `modules/team/`, `path.module`
> points to `./modules/team`, not the root workspace! Pass `dir = "${path.module}/out"`
> in from the root module so `local_file.env` keeps the exact path `out/shop.env`
> and `out/payments.env`; otherwise Terraform will plan a replacement.

## Do it

The workspace is already applied with duplicated root resources for `shop` and
`payments`. Pressing **Run** runs `terraform init` and `terraform plan` only.

1. Create `modules/team/main.tf` with inputs `name` and `dir`, resources
   `random_password.db` and `local_file.env` (matching the existing `content` and
   `file_permission = "0600"`), and `output "env_file"`.
2. In root `main.tf`, replace the four duplicated resources with
   `module "team"` using `source = "./modules/team"` and
   `for_each = toset(["shop", "payments"])`.
3. Add `output "env_files"` mapping each team key to `m.env_file`, plus four
   `moved` blocks (`shop_db`, `shop_env`, `payments_db`, `payments_env`).
4. Press **Run** and verify the plan shows **0 to add, 0 to change, 0 to destroy**
   with four `has moved to` notices, then run `terraform apply -auto-approve` in
   the console.
