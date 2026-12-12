---
title: "Fail early: validation and conditions"
summary: Reject bad inputs at plan time with your own messages, using variable validation, preconditions, postconditions and `check` blocks.
kind: config
stage: failure
minutes: 10
concepts: [conditions, check-blocks]
assumes: [core/variables]
sources:
  - target/terraform/internal/configs/checks.go#CheckRule
commands:
  - terraform plan -var env=qa
  - terraform plan -var env=prod -var replicas=1
  - terraform plan -var env=prod -var replicas=4
checks:
  - id: bad-env
    type: probe
    title: "`env=qa` is rejected at plan time"
    run: terraform plan -input=false -no-color -var env=qa
    exit: nonzero
    output_regex: Invalid value for variable
    fail: "`terraform plan -var env=qa` should fail with your validation message. Add a `validation` block to `env`."
  - id: bad-replicas
    type: probe
    title: "`replicas=0` and `replicas=11` are rejected"
    run: "! terraform plan -input=false -no-color -var replicas=0 >/dev/null 2>&1 && ! terraform plan -input=false -no-color -var replicas=11"
    fail: "Both `-var replicas=0` and `-var replicas=11` should fail the plan. Add a `validation` block to `replicas`."
  - id: prod-two
    type: probe
    title: Prod with one replica is stopped before anything is written
    run: terraform plan -input=false -no-color -var env=prod -var replicas=1
    exit: nonzero
    output_regex: (Resource precondition failed|Invalid value for variable)
    fail: "`-var env=prod -var replicas=1` should fail the plan. Use a `precondition` on the resource (or a validation that reads both variables)."
  - id: prod-ok
    type: probe
    title: Prod with three replicas plans fine
    run: terraform plan -input=false -no-color -var env=prod -var replicas=3
    fail: "`-var env=prod -var replicas=3` should plan without errors."
  - id: clean
    type: plan
    title: The defaults apply and nothing is left to do
    no_changes: true
hints:
  - "Put `validation { condition = contains([\"dev\", \"staging\", \"prod\"], var.env)  error_message = \"...\" }` inside `variable \"env\"`, and `condition = var.replicas >= 1 && var.replicas <= 10` inside `variable \"replicas\"`."
  - "Express 'if prod, then at least 2 replicas' as `var.env != \"prod\" || var.replicas >= 2` inside `lifecycle { precondition { ... } }` on `local_file.deploy`."
  - "A `check` block at top level warns without failing the run—useful for advisories like preferring an odd replica count in prod."
---

The cheapest time to catch a bad configuration is during `plan`, before Terraform
touches any infrastructure. Terraform gives you four assertion mechanisms, ordered
from strictest to gentlest:

| Location | Block | When it runs | On failure |
|---|---|---|---|
| `variable` | `validation` | Before planning | Error (plan aborts) |
| `resource` / `data` | `lifecycle { precondition }` | Before planning/applying that object | Error (blocks change) |
| `resource` / `data` | `lifecycle { postcondition }` | After planning/applying; can read `self` | Error (blocks dependents) |
| Top level | `check { assert }` | End of every plan and apply | **Warning** only |

Every rule takes a boolean `condition` (must evaluate to `true` to pass) and an
`error_message`. Write messages for a colleague debugging at 2 a.m.: state what
failed and what value was received.

## Writing validations, conditions, and checks

Use `validation` inside a `variable` block for rules about that input's domain,
`precondition` / `postcondition` inside a resource's `lifecycle` block for rules
about how inputs combine or what the provider returned, and `check` for non-blocking
health or policy advisories:

```hcl
variable "tier" {
  type = string
  validation {
    condition     = contains(["standard", "gold"], var.tier)
    error_message = "tier must be standard or gold, got ${var.tier}."
  }
}

resource "local_file" "service" {
  filename = "${path.module}/out/shop.conf"
  content  = "tier=${var.tier}\nmin_nodes=${var.min_nodes}\n"

  lifecycle {
    precondition {
      condition     = var.tier != "gold" || var.min_nodes >= 2
      error_message = "gold tier requires at least 2 nodes, got ${var.min_nodes}."
    }
    postcondition {
      condition     = length(self.content) > 0
      error_message = "Generated config file must not be empty."
    }
  }
}

check "quorum_advice" {
  assert {
    condition     = var.tier != "gold" || var.min_nodes % 2 == 1
    error_message = "Even node counts in gold tier can split a quorum."
  }
}
```

Terraform 1.9+ allows `validation` blocks to reference other variables too, but
placing cross-variable rules in a resource `precondition` keeps the error pointing
directly at the resource that enforces the requirement.

> [!TIP]
> Watch your boolean logic in preconditions: "production needs at least 2 replicas"
> means **either** `env` is not `prod`, **or** `replicas >= 2`
> (`var.env != "prod" || var.replicas >= 2`). Writing `var.replicas >= 2` alone
> would reject `dev` and `staging` with 1 replica.

## Do it

The starter in `main.tf` accepts any `env` string, any `replicas` number, and
allows `prod` with 1 replica.

1. Add a `validation` block to `variable "env"` allowing only `"dev"`, `"staging"`,
   and `"prod"`.
2. Add a `validation` block to `variable "replicas"` requiring both bounds:
   between `1` and `10` inclusive.
3. Add a `lifecycle { precondition { ... } }` block on `local_file.deploy`
   rejecting `env = "prod"` when `replicas < 2` (and optionally a `postcondition`
   or top-level `check`).
4. Press **Run** to apply the defaults, then test the guardrails in the console:

```bash
terraform plan -var env=qa
terraform plan -var env=prod -var replicas=1
terraform plan -var env=prod -var replicas=4
```
