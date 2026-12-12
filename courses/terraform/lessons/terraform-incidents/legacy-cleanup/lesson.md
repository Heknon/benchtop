---
title: Shop went down during a cleanup PR
summary: "shop was down for minutes this afternoon. The only merge was 'remove legacy project'."
kind: incident
stage: capstone
minutes: 15
concepts: [count-vs-for-each, namespace-destroy]
assumes: [core/count-shift]
sources:
  - target/terraform/internal/terraform/eval_count.go#evaluateCountExpression
incident:
  duration_s: 900
  steady_state: {query: "availability:shop:10", label: "shop availability (10 s)"}
  timeline:
    - {at: {min: 60, max: 150}, fault: true, set: {"ci-apply:remove-legacy": {}}}
    - {after: 200, set: {"ci-apply:docs-only": {every_s: 600}}}
hints:
  - "Find the cleanup commit with `git log --oneline` and inspect its diff with `git show`—pay attention to how projects are declared and which position in the list was removed."
  - "Read the cleanup run's CI log in `ci/runs/` from top to bottom—both the planned actions and the error at the end."
  - "Compare `oc get ns kestrel-shop -o jsonpath='{.metadata.creationTimestamp}'` against the timestamps of the cleanup CI run and the later CI run that followed it."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the outage start? (to the minute)
      tolerance_s: 90
    - id: cause
      prompt: Why did removing an empty project take the shop down?
      options:
        - {id: count, label: "Projects are a `count` list: removing the first entry shifted every later index, so Terraform replaced (destroyed and recreated) the shop and payments namespaces"}
        - {id: dependency, label: "The shop depended on the legacy project's resources"}
        - {id: quota, label: "Removing a project changed the cluster quota"}
      answer: count
      explanation: "With `count`, Terraform keys state entries by integer position: `project[0]` was legacy, `[1]` shop, and `[2]` payments. Removing element `0` shifted `[0]` to shop and `[1]` to payments. Because a namespace's name is immutable (`ForceNew`), Terraform destroyed and recreated both namespaces—and deleting a namespace cascades to every Pod, Service, and workload inside it."
    - id: evidence
      kind: evidence
      prompt: Show where Terraform planned to destroy the shop's namespace.
      expect_regex: 'kubernetes_namespace_v1\.project\[[01]\][^\n]*(must be replaced|will be destroyed)'
      hint: The CI run of the cleanup merge printed its plan.
      explanation: "A `must be replaced` or `will be destroyed` line on a namespace is a hard stop in plan review. In production, pairing `lifecycle { prevent_destroy = true }` with automated plan checks catches destructive index shifts before apply."
    - id: duration
      prompt: Why did the shop stay down until a later, unrelated CI run?
      options:
        - {id: failed, label: "The cleanup apply destroyed the shop and payments namespaces, then failed to create their replacements while the old ones were still terminating; nothing recreated them until the next apply"}
        - {id: dns, label: "DNS took minutes to update"}
        - {id: image, label: "The image had to be pulled again"}
      answer: failed
      explanation: "Namespace deletion in Kubernetes and OpenShift is asynchronous: `DELETE` returns while finalizers drain the namespace in `Terminating` state. Terraform immediately tried to create the replacement `kestrel-shop`, collided with the still-terminating namespace, and aborted. The workloads inside were already gone, so the outage persisted until the next CI run (a docs change) refreshed state, saw the missing objects, and recreated them."
    - id: fix
      prompt: What would have made the cleanup safe?
      options:
        - {id: foreach, label: "`for_each = toset(local.projects)` keyed by name, with `moved` blocks from `project[1]` to `project[\"shop\"]`, and so on"}
        - {id: last, label: "Always add new projects at the end of the list"}
        - {id: target, label: "Apply with `-target` next time"}
      answer: foreach
      explanation: "Keying with `for_each = toset(local.projects)` binds each namespace's state address to its stable name (`project[\"shop\"]`), so retiring one project never shifts any other. Adding `moved` blocks migrates existing state addresses in place without replacement; appending at the end still fails whenever an older project is removed, and `-target` only papers over the underlying addressing flaw."
---

**From `#incident-room`, 15:31:** *"Shop was down for several minutes this afternoon, and payments went down at the same time. The only merge in that window was 'remove legacy project', and `kestrel-legacy` has been empty for months."*

Both `kestrel-shop` and `kestrel-payments` are OpenShift projects managed by `kestrel-platform`. The chart tracks `shop availability (10 s)` through the router, showing both when traffic dropped and when it recovered.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity: `git log`, `git show`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can change the platform.

**How to investigate:** Correlate the outage window on the availability chart with the commits in `git log` and the CI logs in `ci/runs/`. Inspect what the cleanup PR changed in Terraform, read the full apply output rather than just its summary, and compare the live namespaces' creation timestamps against the CI timeline to see why recovery happened when it did.

Press **Start incident**. Wait for the drop to appear, then trace both the cause of the outage and the reason it lasted until a later pipeline run.
