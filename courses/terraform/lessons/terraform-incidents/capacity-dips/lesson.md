---
title: Capacity drops every time CI runs
summary: "Every pipeline run, shop's latency spikes for a few minutes. CI only changes docs."
kind: incident
stage: capstone
minutes: 12
concepts: [replicas-vs-hpa, drift, gitops-boundary]
assumes: [openshift/hpa]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_horizontal_pod_autoscaler_v2.go#resourceKubernetesHorizontalPodAutoscalerV2
incident:
  duration_s: 900
  steady_state: {query: "replicas:shop", label: "shop ready replicas"}
  timeline:
    - {at: {min: 45, max: 120}, set: {"oc-create:hpa-shop": {max: 6, every_s: 20}}}
    - {after: 60, fault: true, set: {"ci-apply:docs-only": {every_s: 100}}}
hints:
  - "Start by listing everything controlling pod count in `kestrel-shop`: run `oc get deployment,hpa -n kestrel-shop` and watch how the numbers change."
  - "Check whether everything you found in `kestrel-shop` is managed by the repository (`git grep -n autoscal`) and inspect `metadata.managedFields` on the HPA (`oc get hpa -n kestrel-shop -o yaml`)."
  - "Run `terraform plan -var-file=prod.tfvars` while shop is scaled above 2 replicas and read the exact attribute diff Terraform wants to apply."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the first capacity drop happen? (to the minute)
      tolerance_s: 90
    - id: cause
      prompt: What drops the replica count?
      options:
        - {id: tf, label: "Every CI apply sets `replicas` back to 2, the value in the repo, undoing the autoscaler"}
        - {id: hpa, label: "The autoscaler is misconfigured and scales down by itself"}
        - {id: crash, label: "Pods crash during each deploy"}
      answer: tf
      explanation: "Terraform does not apply a git diff; on every run it reconciles every resource in the configuration against live cluster state. Because both Terraform and the HPA write `spec.replicas`, even a docs-only CI apply resets the Deployment back to `2` until the HPA's next control loop scales it back up."
    - id: origin
      prompt: Where did the autoscaler come from?
      options:
        - {id: oc, label: "Someone created it with `oc autoscale`; it isn't in the repository"}
        - {id: module, label: "modules/app creates it"}
        - {id: operator, label: "OpenShift creates one for every Deployment"}
      answer: oc
      explanation: "`git grep autoscal` returns nothing, and the HPA's `metadata.managedFields` show it was created out-of-band rather than by Terraform. In production, untracked cluster controllers mutating fields declared in Terraform create recurring drift loops that show up as periodic flapping."
    - id: evidence
      kind: evidence
      prompt: Show the plan that would cut capacity.
      expect_regex: 'replicas\s*=\s*"?[3-9]"?\s*->\s*"?2"?'
      must_match: 'terraform\s+plan'
      hint: "Run the plan while the shop is scaled up, with prod's var file. If it says the state is locked, CI is running: try again in a few seconds."
      explanation: "Capturing `terraform plan` while the Deployment is scaled up reproduces the exact `replicas = N -> 2` mutation that the next CI run will execute even with zero infrastructure code changes."
    - id: fix
      prompt: What's the lasting fix?
      options:
        - {id: ignore, label: "Bring the HPA into the repo and add `ignore_changes = [spec[0].replicas]` to the Deployment"}
        - {id: bump, label: "Set `replicas = 6` in prod.tfvars"}
        - {id: stop, label: "Stop running CI on docs-only changes"}
      answer: ignore
      explanation: "Enforce one owner per field: manage the HPA in Terraform so its scaling rules are versioned, and add `lifecycle { ignore_changes = [spec[0].replicas] }` on the Deployment so the HPA owns pod count while Terraform owns the pod template. Hardcoding `replicas = 6` wastes off-peak capacity and still fights the HPA, while skipping CI on docs only delays the next reset."
---

**From `#shop-ops`, 14:05:** *"Every time the CI pipeline runs, shop's latency spikes for a few minutes and then recovers on its own. Today's commits only touch docs. Is the CI runner starving the cluster?"*

The `web` Deployment in `kestrel-shop` handles customer traffic. The chart tracks `shop ready replicas` over time so you can watch capacity move as pipeline runs occur.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity: `git log`, `git grep`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can change the cluster or state.

**How to investigate:** Watch the replica chart until you see a drop, then line up the timestamp of that dip with the CI logs in `ci/runs/`. Inspect every resource active in `kestrel-shop` alongside what `kestrel-platform` declares in code—pay close attention to whether two controllers disagree on the same live field.

Press **Start incident**, watch the chart for a couple of minutes so the pattern appears, then investigate.
