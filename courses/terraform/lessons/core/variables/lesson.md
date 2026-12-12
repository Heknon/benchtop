---
title: Variables, expressions and outputs
summary: Declare typed inputs with defaults, reshape a list into a map with a `for` expression, and expose the result as outputs.
kind: config
stage: options
minutes: 10
concepts: [variables-outputs, expressions, dynamic-blocks]
assumes: [core/first-apply]
sources:
  - target/terraform/internal/command/arguments/vars.go:25
  - target/terraform/internal/lang/langrefs/references.go
commands:
  - terraform output
  - terraform output -json by_name
  - terraform console
checks:
  - id: map
    type: outputs
    title: "`by_name` maps each team to its size and tier"
    equals:
      by_name:
        payments: {size: 2, tier: gold}
        search: {size: 1, tier: standard}
        shop: {size: 3, tier: standard}
    hint: "`{ for t in var.teams : t.name => { size = length(t.members), tier = t.tier } }`. A missing `tier` comes from `optional(string, \"standard\")` in the type."
  - id: not-hardcoded
    type: probe
    title: The map is computed from the input, not typed in
    run: terraform apply -auto-approve -input=false -var 'teams=[{name="x",members=["a","b"]}]' >/dev/null && test "$(terraform output -json by_name | jq -c .)" = '{"x":{"size":2,"tier":"standard"}}'
    fail: With `-var 'teams=[{name="x",members=["a","b"]}]'` the output should be `{"x":{"size":2,"tier":"standard"}}`. Build `by_name` from `var.teams`.
  - id: precedence
    type: probe
    title: "`-var env=prod` overrides terraform.tfvars"
    run: terraform apply -auto-approve -input=false -var env=prod >/dev/null && test "$(terraform output -raw prefix)" = prod-kestrel
    fail: With `-var env=prod`, the `prefix` output should be `prod-kestrel`. Build it from `var.env`.
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "Declare `tier = optional(string, \"standard\")` inside `object({ ... })`. Leaving off the second argument makes missing values `null` instead of `\"standard\"`."
  - "A `for` expression in braces builds a map: `{ for item in list : key => { ... } }`. Use `length(t.members)` for the member count."
  - "Try expressions interactively in the console with `terraform console` (for example, `[for t in var.teams : t.name]`), then press **Run** after editing."
---

A Terraform configuration works like a function: it accepts typed **input variables**
(`var.<name>`), reshapes them into **local values** (`local.<name>`), and exposes
results through **outputs**.

## Typed inputs and precedence

An input variable's `type` acts as a contract checked before any plan runs. For
structured inputs, `object({ ... })` defines exact attribute types, and
`optional(type, default)` fills in attributes that a caller omits:

```hcl
variable "services" {
  type = list(object({
    name  = string
    ports = list(number)
    tier  = optional(string, "standard") # defaults to "standard" when omitted
  }))
}
```

A variable with no `default` is required. Terraform loads variable values from
multiple sources; when the same variable is set in more than one place, **later
sources win**:

| Priority | Source | Example |
|---|---|---|
| 1 (lowest) | `default` in the `variable` block | `default = "dev"` |
| 2 | `TF_VAR_<name>` environment variable | `TF_VAR_env=staging` |
| 3 | `terraform.tfvars`, then `*.auto.tfvars` | `env = "dev"` |
| 4 (highest) | `-var-file=...` and `-var` CLI flags, in order | `-var env=prod` |

This precedence lets a shared `terraform.tfvars` supply defaults while CI or a
release command overrides `env` on the command line with `-var env=prod`.

## Locals, `for` expressions, and outputs

Use a `locals` block (plural) to compute derived values once and reference them as
`local.<name>` (singular). A `for` expression in `{ ... }` builds a map, while
`[ ... ]` builds a list:

```hcl
locals {
  by_service = {
    for s in var.services : s.name => {
      port_count = length(s.ports)
      tier       = s.tier
    }
  }
}

output "env_label" {
  value = "${var.env}-kestrel"
}
```

Keying a map by a stable name (`s.name`) instead of list index becomes essential
later when `for_each` manages real resources. For resources that accept repeating
nested blocks (such as a Kubernetes container's `port` or `env` blocks), HCL
provides the same pattern via `dynamic "port" { for_each = ... }`, which you will
use on OpenShift.

> [!WARNING]
> Always derive `locals` and `output` values from `var.*` instead of copying values
> from `terraform.tfvars`. Grading probes re-apply your configuration with custom
> `-var` overrides to verify it responds to input changes.

## Do it

`terraform.tfvars` already sets `env = "dev"` and defines three teams (`shop`,
`payments`, and `search`), only one of which sets `tier`.

1. In `main.tf`, declare `variable "teams"` as a `list(object({ ... }))` with
   `name` (`string`), `members` (`list(string)`), and `tier` (`optional(string, "standard")`).
2. Fill in `local.by_name` using a `for` expression mapping each team's `name` to
   `{ size = length(t.members), tier = t.tier }`.
3. Add two outputs: `by_name` (returning `local.by_name`) and `prefix` (returning
   `"${var.env}-kestrel"`).
4. Press **Run**, then inspect `terraform output -json by_name` in the console.
