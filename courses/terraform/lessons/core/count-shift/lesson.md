---
title: Remove one item, lose two
summary: See why removing the middle item of a `count` list replaces everything after it, then switch to `for_each` with `moved` blocks so only the removed item goes.
kind: config
stage: failure
minutes: 12
concepts: [count-vs-for-each, moved-blocks]
assumes: [core/variables]
sources:
  - target/terraform/internal/terraform/eval_count.go#evaluateCountExpression
  - target/terraform/internal/configs/moved.go#decodeMovedBlock
run: terraform plan -input=false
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
  - id: legacy-gone
    type: files
    title: Legacy's credentials file is gone
    path: out/legacy.env
    absent: true
    hint: Remove "legacy" from the list and apply. Read the plan first.
  - id: two-passwords
    type: state
    title: Only two passwords are left
    where: {type: random_password}
    count: 2
    hint: State still holds legacy's password. Apply after removing "legacy".
  - id: passwords-kept
    type: probe
    title: Shop and payments keep their passwords
    run: cmp -s out/shop.env ../shop.orig && cmp -s out/payments.env ../payments.orig
    fail: "A password changed: Terraform replaced a resource it should have kept. Run Reset to start again, and read the plan before you apply."
  - id: by-name
    type: state
    title: Resources are keyed by team name
    where: {address: 'random_password.db["*"]'}
    count: 2
    hint: "Use `for_each = toset(var.teams)` (or a `set(string)` variable). Then the address is `random_password.db[\"shop\"]`, not `random_password.db[0]`."
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "First, remove `\"legacy\"` from `default` and press **Run** (which only plans). Notice that `local_file.credentials[1]` would be replaced and `[2]` destroyed—shifting `payments` onto `legacy`'s slot."
  - "Change `count = length(var.teams)` to `for_each = toset(var.teams)` (or change `variable \"teams\"` to `type = set(string)`), then replace `var.teams[count.index]` and `[count.index]` with `each.key`."
  - "Add four `moved` blocks—one for each surviving instance of `random_password.db` and `local_file.credentials` (`[0]` -> `[\"shop\"]` and `[2]` -> `[\"payments\"]`). Leave `[1]` unmoved so Terraform destroys `legacy`."
  - "Only run `terraform apply -auto-approve` in the console once `terraform plan` shows 2 destroys (`legacy` only) and 0 creations or replacements."
---

`count` creates `N` instances of a resource and identifies each one in state by its
**integer position**: `[0]`, `[1]`, `[2]`. That works fine for toggleable resources
(`count = var.enabled ? 1 : 0`) or interchangeable replicas, but it breaks badly
whenever items have distinct identities.

## Why removing one item breaks the next

Terraform matches configuration to state by **address**. When `"legacy"` is removed
from `["shop", "legacy", "payments"]`, every element after it shifts down by one:

```text
State (before):   [0] = "shop"     [1] = "legacy"     [2] = "payments"
Config (after):   [0] = "shop"     [1] = "payments"   (no [2])
                                        ▲
                 Terraform sees [1] changed and [2] deleted!
```

Because `local_file.credentials[1]` now points at `payments.env` with `[1]`'s
password (which was `legacy`'s password!), Terraform destroys `[2]` (`payments.env`
and `payments`'s real password) and overwrites `payments.env` with `legacy`'s old
password—locking `payments` out of its database.

## Stable keys with `for_each` and `moved`

`for_each` accepts a **set** or **map** and addresses each instance by key
(`["shop"]`, `["payments"]`). Removing `"legacy"` touches only `["legacy"]`.

```hcl
resource "random_password" "api" {
  for_each = toset(var.services)          # toset() converts list(string) to a set
  length   = 20
}

resource "local_file" "env" {
  for_each = toset(var.services)
  filename = "${path.module}/out/${each.key}.env"
  content  = "TOKEN=${random_password.api[each.key].result}\n"
}
```

Switching an existing resource from `count` to `for_each` changes its address
format (`[0]` becomes `["shop"]`). Without guidance, Terraform plans to destroy the
numbered instances and create brand-new keyed ones. A **`moved` block** tells
Terraform to rename the address in state in place, without touching the underlying
object:

```hcl
moved {
  from = random_password.api[0]
  to   = random_password.api["shop"]
}
```

Keep `moved` blocks around until every environment has applied the rename (shared
modules typically keep them for a release or two).

> [!CAUTION]
> Remember to add `moved` blocks for **every** surviving resource whose address
> changed—here both `random_password.db` and `local_file.credentials` for `shop`
> (`[0]`) and `payments` (`[2]`). Do **not** add a `moved` block for `[1]`
> (`legacy`), because you want Terraform to destroy it.

## Do it

The workspace is already applied with `["shop", "legacy", "payments"]`. Pressing
**Run** executes `terraform plan` only—it will not apply anything until you run
`terraform apply` in the console.

1. Inspect current state addresses with `terraform state list`.
2. Try removing `"legacy"` from `default` in `main.tf` and press **Run** to see
   the index-shift problem in the plan (do not apply yet).
3. Switch both `random_password.db` and `local_file.credentials` from `count` to
   `for_each` keyed by team name, and add `moved` blocks mapping `[0]` to `"shop"`
   and `[2]` to `"payments"` for both resources.
4. Press **Run** and verify the plan shows **0 to add, 0 to change, 2 to destroy**
   (only `legacy`'s password and file), with four `has moved to` notices.
5. Apply in the console with `terraform apply -auto-approve`. If a password gets
   replaced by mistake, press **Reset** to restore the original state.
