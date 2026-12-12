---
title: "Plans in CI: `-out`, exit codes, `-target`"
summary: Save a plan for review, read its exit code, see a stale plan rejected after a targeted hotfix, and converge what `-target` left behind.
kind: task
stage: failure
minutes: 10
concepts: [saved-plans, targeting]
assumes: [core/first-apply]
sources:
  - target/terraform/internal/plans/plan.go#Plan
  - target/terraform/internal/command/arguments/plan.go:19
  - target/terraform/internal/command/arguments/extended.go:83
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
  clean: true
commands:
  - terraform plan -detailed-exitcode -out=ci.tfplan
  - terraform apply -target=kubernetes_config_map_v1.flags
  - terraform apply ci.tfplan
checks:
  - id: exit-code
    type: console
    title: "`plan -detailed-exitcode` told CI there are changes (exit 2)"
    regex: terraform plan\b.*-detailed-exitcode
    exit: 2
    hint: "`terraform plan -detailed-exitcode -out=ci.tfplan`: exit 0 means no changes, 2 means changes, 1 means an error."
  - id: hotfix
    type: console
    title: The hotfix shipped only `flags`
    regex: terraform apply\b.*-target=?\s*kubernetes_config_map_v1\.flags
    hint: "Ship the hotfix alone: `terraform apply -target=kubernetes_config_map_v1.flags`, so `prices` waits for its review."
  - id: stale
    type: console
    title: Applying the reviewed plan after the hotfix was refused
    regex: terraform apply\b.*\bci\.tfplan
    succeeded: false
    output_regex: (?i)stale
    hint: "After the hotfix, run `terraform apply ci.tfplan` (the plan saved before it) and read why it's refused."
  - id: flags
    type: k8s
    title: "`flags` has the new checkout on"
    kind: configmap
    namespace: "{ws}-shop"
    name: flags
    expect: {data.new_checkout: "true"}
  - id: prices
    type: k8s
    title: "`prices` is in USD"
    kind: configmap
    namespace: "{ws}-shop"
    name: prices
    expect: {data.currency: USD}
    hint: "`-target` applied only `flags`. A fresh plan shows what's left; apply that."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Save the plan and get a CI-friendly exit code with `terraform plan -detailed-exitcode -out=ci.tfplan`; exit code `2` signals changes are present."
  - "Ship only `flags` with `terraform apply -auto-approve -target=kubernetes_config_map_v1.flags`, then run `terraform apply ci.tfplan` to see Terraform reject the stale plan."
  - "After the stale-plan error, run a fresh full `terraform plan -out=ci.tfplan && terraform apply ci.tfplan` (or `terraform apply -auto-approve`) so `prices` also updates to `USD`."
---

In CI pipelines, Terraform runs in two stages with a human review in between:

1. **Plan on the pull request:** `terraform plan -detailed-exitcode -out=plan.tfplan` computes the exact diff, saves it as a binary plan file, and returns a machine-readable exit code.
2. **Apply after approval:** `terraform apply plan.tfplan` executes the saved plan verbatim — applying *only* what the reviewer approved, rather than computing a fresh plan that might have changed in the meantime (and without needing `-auto-approve`).

By default, `terraform plan` exits `0` whether changes exist or not. Adding `-detailed-exitcode` lets CI branch cleanly:

| Exit code | Meaning | Typical CI action |
|---|---|---|
| `0` | Succeeded, no changes | Skip approval and apply |
| `1` | Error (syntax, auth, provider failure) | Fail the pipeline |
| `2` | Succeeded, changes present | Post diff for review and archive the `.tfplan` artifact |

A saved plan embeds the exact state snapshot (lineage and serial) it was built from. If *any* other apply modifies state before the plan runs, Terraform rejects `terraform apply plan.tfplan` with **`Saved plan is stale`**. That refusal is a safety guard: the reviewer approved changes against a world that no longer exists, so CI must re-plan and re-review.

During an outage, teams sometimes use **`-target=ADDRESS`** to apply one urgent resource (and its dependencies) while holding back other pending changes:

```bash
# 1. CI saves a plan with machine-readable exit status (0=clean, 1=error, 2=changes)
terraform plan -detailed-exitcode -out=plan.tfplan

# 2. Emergency hotfix applies only one resource, bumping the state serial
terraform apply -auto-approve -target=kubernetes_config_map_v1.limits

# 3. Attempting to apply the earlier saved plan now fails as stale
terraform apply plan.tfplan
```

> [!WARNING]
> Treat `-target` strictly as an emergency escape hatch: everything outside the targeted address stays unapplied, leaving code and cluster out of sync until a full apply converges the workspace. Also treat saved `.tfplan` files like state files — they contain full attribute values (including secrets) and should never be committed to Git.

## Do it

Your workspace already has namespace `{ws}-shop` with two ConfigMaps (`flags` with `new_checkout = "false"`, and `prices` with `currency = "EUR"`). `main.tf` represents a pull request that changes both (`new_checkout = "true"` and `currency = "USD"`). Play through the CI sequence in the console:

1. Run `terraform plan -detailed-exitcode -out=ci.tfplan` and observe exit code `2` (changes present).
2. Ship the urgent `flags` hotfix alone using `terraform apply -auto-approve -target=kubernetes_config_map_v1.flags`, leaving `prices` waiting.
3. Try applying the previously reviewed plan (`terraform apply ci.tfplan`) and read why Terraform refuses it as stale.
4. Generate a fresh plan (or run a full `terraform apply`) so `prices` updates to `USD` and the workspace converges to a clean plan.

