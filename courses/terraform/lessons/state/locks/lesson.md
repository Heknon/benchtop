---
title: A stuck lock
summary: Diagnose "Error acquiring the state lock" left by a killed apply, check that nobody is still running, and release the lock safely.
kind: task
stage: failure
minutes: 8
concepts: [state-locking]
assumes: [state/kubernetes-backend]
sources:
  - target/terraform/internal/states/statemgr/locker.go#Locker
  - target/terraform/internal/command/unlock.go#UnlockCommand
setup:
  run:
    - oc create namespace $WS-state
    - terraform init -input=false -no-color -backend-config="namespace=$WS-state"
    - terraform apply -auto-approve -input=false -no-color
    - echo "CI job 4711 starts an apply, and the runner is killed 8 seconds in"; timeout -s KILL 8 terraform apply -auto-approve -input=false -no-color -var slow=true || true
  clean: true
commands:
  - terraform plan
  - oc get lease -n {ws}-state -o yaml
  - terraform force-unlock <ID>
checks:
  - id: released
    type: k8s
    title: The lock Lease has no holder
    kind: lease
    namespace: "{ws}-state"
    name: lock-tfstate-default-shop
    expect: {spec.holderIdentity: {absent: true}}
    hint: "`terraform force-unlock <ID>` releases it. The ID is in the error message, and in the Lease's `spec.holderIdentity`."
  - id: looked
    type: console
    title: You read the lock's owner before releasing it
    regex: terraform force-unlock
    before: (oc|kubectl) (get|describe) lease|terraform (plan|apply)
    hint_order: "Before releasing a lock, read who holds it and since when: `oc get lease -n {ws}-state -o yaml` (the `lock-info` annotation), or the error from `terraform plan`."
  - id: shipped
    type: k8s
    title: "The `release` ConfigMap is applied"
    kind: configmap
    namespace: "{ws}-shop"
    name: release
    expect: {data.version: 2.3.0}
    hint: "Releasing the lock is half the job: apply, so `release` ships."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Inspect the lock first: run `terraform plan` (which prints the full `Lock Info` block) or `oc get lease -n $WS-state -o yaml` (which shows `spec.holderIdentity` and the `app.terraform.io/lock-info` annotation)."
  - "Because CI job 4711 was SIGKILLed, no apply is still running. Release the Lease with `terraform force-unlock -force <ID>` using the exact UUID from `Lock Info` / `holderIdentity`."
  - "Releasing the lock only clears the Lease: run `terraform plan` to confirm state is healthy, then `terraform apply -auto-approve` to ship the `release` ConfigMap."
---

Whenever a remote backend runs a command that reads and writes state — including `plan` and `apply` — Terraform acquires a **state lock** first. Without locking, two concurrent applies could read the same state, change different objects, and write back one after the other, with the second write silently erasing the first run's records.

With the `kubernetes` backend, the lock is a Kubernetes `Lease` object named `lock-tfstate-<workspace>-<secret_suffix>` in the state namespace. Its `spec.holderIdentity` holds the lock UUID, and its `app.terraform.io/lock-info` annotation records who took the lock, what operation they ran, and when.

Terraform releases the lock automatically on normal exit and on `Ctrl-C`. However, if a process dies abruptly — `kill -9`, an OOM kill, or a CI runner that vanishes mid-run — Terraform never gets a chance to release it. Every subsequent run fails with:

```text
Error: Error acquiring the state lock
Lock Info:
  ID:        b6e47a33-1f02-4c8d-9a4e-7c812e9d01a4
  Operation: OperationTypeApply
  Who:       runner@ci-4711
  Created:   2026-12-12 08:44:04 UTC
```

You can inspect the Lease directly in the cluster and release an orphaned lock using its exact ID:

```bash
# Inspect lock metadata in the state namespace
oc get lease -n kestrel-state -o yaml

# Release a confirmed-dead lock (-force skips the interactive yes/no prompt)
terraform force-unlock -force b6e47a33-1f02-4c8d-9a4e-7c812e9d01a4
```

> [!CAUTION]
> Never force a lock release as a reflex. If the lock holder is still actively applying, forcing the lock lets two writers mutate state at the same time and corrupts it. Always verify three things first:
> 1. **Who and when:** read `Who`, `Operation`, and `Created` from the error or Lease YAML.
> 2. **Is it still running?** Check the CI job or ask the teammate — a lock a few minutes old on a slow apply is usually a live run.
> 3. **Plan after releasing:** a process killed mid-apply may have created or changed objects before writing state. Always review a fresh `terraform plan` before applying.

Passing `-lock=false` skips locking for a single command. It is useful for a read-only `terraform plan -lock=false` during diagnosis, and dangerous for `apply`.

## Do it

CI job 4711 was killed mid-apply, leaving a stuck lock Lease (`lock-tfstate-default-shop`) in `{ws}-state`. Meanwhile, `main.tf` adds a new `release` ConfigMap (`version = "2.3.0"`) that needs to ship to `{ws}-shop`.

1. Inspect who holds the lock and when it was created by running `terraform plan` or `oc get lease -n $WS-state -o yaml`.
2. Since CI job 4711 is confirmed dead, release the Lease using the command above with the exact lock ID from `Lock Info` (or `spec.holderIdentity`).
3. Run `terraform plan` to confirm the state is intact and only `release` is pending, then run `terraform apply` to ship `release` and reach a clean plan.

