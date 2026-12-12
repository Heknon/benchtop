---
title: Test a module with `terraform test`
summary: Write tests with mock providers that pass on the module and fail on broken versions of it.
kind: config
stage: options
minutes: 12
concepts: [terraform-test]
assumes: [core/modules]
sources:
  - target/terraform/internal/command/test.go#TestCommand
  - target/terraform/internal/configs/mock_provider.go:305
file: tests/team.tftest.hcl
run: terraform init -input=false -no-color && terraform test -no-color
checks:
  - id: own-tests
    type: probe
    title: Your tests pass on this module
    run: terraform test -no-color
    fail: "`terraform test` fails on the module as it is. Fix the test, not the module."
  - id: runs
    type: files
    title: The test file has at least three `run` blocks
    path: tests/team.tftest.hcl
    regex: '(?s)(^run\s+"[^"]+".*){3}'
    fail: Write at least three `run` blocks, one per behaviour.
  - id: catches
    type: test
    title: Your tests catch three broken versions of the module
    variants:
      - {name: good, dir: variants/good, expect: pass}
      - {name: wrong-name, dir: variants/wrong-name, expect: fail, why: "the file is always called team.env"}
      - {name: short-password, dir: variants/short-password, expect: fail, why: "passwords are 8 characters"}
      - {name: no-team-line, dir: variants/no-team-line, expect: fail, why: "the file has no TEAM= line"}
hints:
  - "Start `tests/team.tftest.hcl` with `mock_provider \"local\" {}`, `mock_provider \"random\" {}`, and a top-level `variables { name = \"shop\"  dir = \"out\" }` block."
  - "Inside `assert`, reference the module's resources directly (`local_file.env.filename`, `random_password.db.length`, `local_file.env.content`) or outputs (`output.env_file`)."
  - "Use `command = plan` for inputs/settings known at plan time, and `command = apply` when checking `local_file.env.content` (which interpolates the generated password). With mock providers, `apply` writes nothing to disk."
---

`terraform test` discovers `*.tftest.hcl` files under `tests/` and executes each
`run` block in order against the module in the current directory. Every `run`
plans or applies the module with a set of inputs and evaluates its `assert`
blocks.

## Mock providers and `run` blocks

Real `apply` runs are slow and require cloud or cluster credentials. A
**`mock_provider`** replaces a provider with an in-memory stub: `random` returns
placeholder strings and `local` writes nothing to disk. You can also customize
stubbed attributes with `mock_resource` or `override_resource` when a test needs
specific values.

```hcl
mock_provider "local" {}
mock_provider "random" {}

# File-level variables apply to every run unless overridden.
variables {
  name = "shop"
  dir  = "out"
}

run "config_path_uses_service_name" {
  command = plan

  assert {
    condition     = local_file.config.filename == "out/shop.conf"
    error_message = "Expected out/shop.conf, got ${local_file.config.filename}."
  }
}

run "config_header_is_written" {
  command = apply # mocked apply populates computed attributes with zero side effects

  assert {
    condition     = startswith(local_file.config.content, "SERVICE=shop\n")
    error_message = "Config must begin with SERVICE=shop."
  }
}

run "override_for_another_service" {
  command = plan

  variables {
    name = "payments" # overrides only `name`; `dir` stays "out"
  }

  assert {
    condition     = output.config_file == "out/payments.conf"
    error_message = "Output did not follow the overridden name."
  }
}
```

## Choosing `command = plan` vs. `command = apply`

| Mode | What is known | Best for |
|---|---|---|
| `command = plan` | Input-derived arguments (`filename`, `length`, known outputs) | Fast unit checks on naming, sizing, and validation |
| `command = apply` | All attributes, including provider-generated values (mocked or real) | Checking composed strings (`content`) or multi-step state transitions |

Inside an `assert`, you refer to the module's resources exactly as the module
itself does (`local_file.env.filename`, `random_password.db.length`), and to
module outputs as `output.<name>`.

> [!TIP]
> A test is only useful if it **fails when the module breaks**. Pick realistic
> test inputs like `name = "shop"`—not `name = "team"`, which would accidentally
> pass if a buggy module hardcoded `team.env`! Also make sure you supply **both**
> required variables (`name` and `dir`) in `variables { ... }`.

## Do it

The workspace contains the `team` module in `main.tf` (`random_password.db`,
`local_file.env`, and `output.env_file`). Write `tests/team.tftest.hcl` with mock
providers, top-level `variables`, and **at least three `run` blocks** verifying:

1. `local_file.env.filename` uses both `var.dir` and `var.name` (not a hardcoded
   name like `team.env`).
2. `random_password.db.length` is at least `20`.
3. `local_file.env.content` starts with `TEAM=<name>\n`.

Press **Run** (`terraform init && terraform test`). Grading runs your test file
against the good module and three broken variants—your tests must pass on the good
module and fail on all three broken ones.
