---
title: Nobody can apply
summary: "Terraform says 'Error acquiring the state lock' for everyone since lunch."
kind: incident
stage: capstone
minutes: 10
concepts: [state-locking, remote-state]
assumes: [state/locks]
sources:
  - target/terraform/internal/backend/remote-state/kubernetes/backend.go:56
incident:
  duration_s: 900
  timeline:
    - {at: {min: 45, max: 120}, fault: true, set: {"ci-apply-killed": {}}}
    - {after: 20, set: {"ci-apply:docs-only": {every_s: 120}}}
hints:
  - "Run `terraform plan -var-file=prod.tfvars` first and read the `Lock Info` block—note the Lock ID, operation type, holder, and creation timestamp."
  - "Inspect the Kubernetes backend's lock directly in `tf-state` with `oc get lease -n tf-state -o yaml` to confirm the lock metadata and holder identity."
  - "Match that run's timestamp or commit against `git log --oneline` and `ci/runs/`, then read that CI log to the very end to see whether the apply finished, is still running, or stopped mid-flight."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When was the lock taken? (to the minute)
      tolerance_s: 90
    - id: holder
      prompt: Who holds the lock?
      options:
        - {id: ci, label: "A CI run that was killed mid-apply, so it never released it"}
        - {id: person, label: "Someone running terraform from a laptop right now"}
        - {id: ttl, label: "Nobody: locks expire after 15 minutes, it's a display bug"}
      answer: ci
      explanation: "Terraform's Kubernetes backend acquires a `Lease` in `tf-state` before writing state and only deletes or clears it on clean exit. When a CI runner is killed mid-apply (for example by OOM or pod eviction), Terraform never runs its cleanup handler, leaving a stale Lease whose `lock-info` and truncated CI log prove the holder is no longer running."
    - id: evidence
      kind: evidence
      prompt: "Show the lock: a command whose output shows who holds it and since when."
      expect_regex: '(OperationTypeApply|lock-info|holderIdentity)'
      hint: The lock is a Lease named after the state Secret, in tf-state.
      explanation: "The `app.terraform.io/lock-info` annotation on the `Lease` records the Lock ID, operation (`OperationTypeApply`), holder, and creation timestamp—both confirming who took the lock and providing the exact ID required by `terraform force-unlock`."
    - id: safe
      prompt: When is `terraform force-unlock <ID>` safe?
      options:
        - {id: dead, label: "Once you've confirmed the run that holds it is dead (its job is gone, its log ends), and then with exactly that ID"}
        - {id: always, label: "Any time: unlocking can't hurt"}
        - {id: never, label: "Never: delete the state Secret and start over"}
      answer: dead
      explanation: "Forcing a lock free while a writer is still active allows two Terraform processes to mutate infrastructure and overwrite the state file simultaneously, risking state corruption. Once you verify the holding job is dead, running `terraform force-unlock <ID>` with that exact ID is routine—and you should follow it with a `terraform plan` to audit any partial changes."
    - id: partial
      prompt: The killed run was applying "Turn gift cards off in prod". What's true now?
      options:
        - {id: unknown, label: "Some of its changes may be live and not in state, or in state and not live: the next plan, after unlocking, tells you"}
        - {id: rolledback, label: "Terraform rolled everything back when it was killed"}
        - {id: done, label: "The change is fully applied; only the lock is left"}
      answer: unknown
      explanation: "Terraform does not have multi-resource transactions or automatic rollback. Provider API calls take effect as they execute, while state is only updated at checkpoints; a killed apply can leave live objects ahead of or behind state, so a post-recovery `terraform plan` (which refreshes live objects) is the only reliable way to establish ground truth."
---

**From `#platform`, 13:20:** *"Terraform has failed with `Error acquiring the state lock` for everyone since lunch. The lock message names a CI runner. Can someone just force it free so we can ship?"*

The workloads in `kestrel-platform` are still serving traffic, so there is no availability chart for this incident—instead, the delivery pipeline is blocked. Terraform stores its remote state and lock coordination objects in the `tf-state` namespace using the Kubernetes backend.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity: `git log`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can alter the cluster or state.

**How to investigate:** Run a read-only `terraform plan` to inspect the lock error, then examine the lock object in `tf-state` and match its timestamp and holder against `git log` and `ci/runs/`. Before deciding whether forcing the lock free is safe, verify whether the holder is still active—and what change it was applying when the lock was acquired.

Press **Start incident**. The answer to "can someone just force it free" lives in the evidence, not in a guess.
