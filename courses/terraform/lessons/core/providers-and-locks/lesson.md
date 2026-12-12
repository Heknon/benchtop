---
title: Provider versions and the lock file
summary: Read what `.terraform.lock.hcl` records, see why `init` refuses a new constraint, and upgrade a provider without touching the resources it manages.
kind: task
stage: failure
minutes: 8
concepts: [provider-requirements, lock-file]
assumes: [core/first-apply]
sources:
  - target/terraform/internal/depsfile/locks.go#Locks
  - target/terraform/internal/command/providers_lock.go#ProvidersLockCommand
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
    - terraform output -raw pet > .lab/pet.orig
  clean: true
commands:
  - cat .terraform.lock.hcl
  - terraform version
  - terraform providers
checks:
  - id: lock
    type: files
    title: The lock file pins random 3.9.1 under the new constraint
    path: .terraform.lock.hcl
    regex: 'provider "registry\.terraform\.io/hashicorp/random" \{\s*version\s*=\s*"3\.9\.1"\s*constraints\s*=\s*"[^"]*3\.9[^"]*"'
    fail: "`.terraform.lock.hcl` still records the old random provider. Change the constraint in `main.tf`, then let `terraform init` pick a new version."
  - id: upgrade
    type: console
    title: You upgraded with `init -upgrade`
    regex: terraform init\b.*-upgrade
    hint: "`terraform init` alone keeps the locked version and fails if it no longer matches the constraint. `terraform init -upgrade` picks the newest version allowed and rewrites the lock."
  - id: same-pet
    type: probe
    title: The pet survived the upgrade
    run: test "$(terraform output -raw pet)" = "$(cat ../pet.orig)"
    fail: The pet's name changed. Upgrading a provider shouldn't replace anything; did you delete the state?
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "Run `cat .terraform.lock.hcl` to inspect the pinned `version`, `constraints`, and `hashes` for `hashicorp/random`."
  - "Change `version = \"~> 3.7.0\"` to `version = \"~> 3.9\"` in `main.tf`, then run `terraform init` first to see why Terraform refuses an implicit upgrade."
  - "Run `terraform init -upgrade` to select 3.9.1 and update `.terraform.lock.hcl`, then run `terraform plan` to confirm zero resource changes."
---

Every Terraform workspace separates two questions: which provider versions your
configuration **accepts**, and which exact binary `terraform init` **locked in**.

## Constraints vs. the lock file

`required_providers` in your `.tf` files declares version **constraints**:

| Constraint | Meaning | Matches |
|---|---|---|
| `= 3.7.2` | Exact version only | `3.7.2` |
| `~> 3.7.0` | Rightmost component may increment (patch upgrades) | `3.7.0`, `3.7.2`, not `3.8.0` |
| `~> 3.9` | Rightmost component may increment (minor upgrades) | `3.9.0`, `3.9.1`, not `4.0.0` |
| `>= 3.9, < 4.0` | Explicit lower and upper bounds | `3.9.x` up to `< 4.0` |

When you run `terraform init`, Terraform resolves each constraint against the
registry (or local mirror) and writes `.terraform.lock.hcl`:

```hcl
provider "registry.terraform.io/hashicorp/random" {
  version     = "3.7.2"
  constraints = "~> 3.7.0"
  hashes      = ["h1:..."]
}
```

Commit `.terraform.lock.hcl` to version control. That guarantees every developer
and CI runner installs the exact same provider bytes, so a newly released provider
cannot silently change a plan on another day.

## Upgrading deliberately with `init -upgrade`

The constraint in `.tf` and the pinned version in `.terraform.lock.hcl` must agree.
If you raise a constraint from `~> 3.7.0` to `~> 3.9` and run plain `terraform init`,
Terraform refuses with:

```text
Error: Failed to query available provider packages
... locked provider registry.terraform.io/hashicorp/random 3.7.2 does not match configured version constraint ~> 3.9
```

That refusal is intentional: upgrading a provider is a code change that deserves a
review. Running `terraform init -upgrade` tells Terraform to pick the newest
matching version and rewrite `.terraform.lock.hcl` so your reviewer can inspect
the diff.

Upgrading a provider swaps the plugin binary—it does **not** touch your managed
resources. State stores attribute values, and the new provider reads them, so the
plan right after an upgrade should report *No changes*.

> [!WARNING]
> Do not delete `.terraform.lock.hcl` to get past an `init` error, and never delete
> `terraform.tfstate`. Deleting the lock file discards recorded hashes (including
> other platforms' hashes from `terraform providers lock -platform=...`), and
> deleting state forces Terraform to recreate `random_pet.name` with a new value.

## Do it

The workspace is already applied on `hashicorp/random` `3.7.2` and manages
`random_pet.name`.

1. Inspect the current lock file and providers in the console:

```bash
cat .terraform.lock.hcl
terraform providers
```

2. Update the `random` constraint in `main.tf` from `"~> 3.7.0"` to `"~> 3.9"`.
3. Run `terraform init` first to see the lock mismatch error.
4. Run `terraform init -upgrade` to upgrade to `3.9.1` and update
   `.terraform.lock.hcl`.
5. Run `terraform plan` (or `terraform apply -auto-approve`) to verify zero changes
   and that `terraform output -raw pet` kept its original name.
