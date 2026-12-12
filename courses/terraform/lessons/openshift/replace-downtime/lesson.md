---
title: "Update or replace: what users see"
summary: Watch the shop's availability through two releases, an image bump and a rename, and see which one Terraform does by destroying first.
kind: experiment
stage: judgment
minutes: 12
concepts: [create-before-destroy, rollout-waits]
assumes: [openshift/deploy-app]
sources:
  - target/terraform/internal/configs/resource.go:63
experiment:
  hypothesis: "The shop stays available (at least 99% of requests in every 10 s window) through both of today's releases."
  steady_state: {backend: traffic, query: "availability:shop:10", label: "shop availability (10 s)", threshold: 0.99, direction: below, interval_s: 2}
  baseline_s: 30
  inject: {"ci-apply:image-bump": {}}
  duration_s: 150
  steps:
    - {at: 110, set: {"ci-apply:rename-deployment": {}}}
  recovery_s: 40
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: "Yes, availability stayed above 99%"}
        - {id: rejected, label: "No, it dropped"}
        - {id: aborted, label: "The experiment was aborted"}
      explanation: "Check the availability chart: the line drops well below the 99% threshold during the second release. Inspect the CI logs next to see which release caused it."
    - id: which
      prompt: Which release caused the drop? The investigation console has the CI logs.
      options:
        - {id: rename, label: "Renaming the Deployment to `storefront`"}
        - {id: image, label: "The 2.0 image release"}
        - {id: both, label: "Both, equally"}
      answer: rename
      explanation: "The image release was an in-place update (`~`): Kubernetes ran a rolling update that waited for new pods to pass readiness before terminating old ones."
    - id: why
      prompt: Why did the rename cause downtime?
      options:
        - {id: replace, label: "A Deployment's name can't change in place, so Terraform replaced it, and by default it destroys the old object before creating the new one"}
        - {id: route, label: "The Route had to be recreated"}
        - {id: pull, label: "The new name needed a new image pull"}
      answer: replace
      explanation: "The CI log shows `-/+ destroy and then create replacement` with `# forces replacement` on `metadata[0].name`. Between destroying the old Deployment and the new pods becoming ready, the Service had zero endpoints."
    - id: fix
      prompt: How would you ship the rename without downtime?
      options:
        - {id: cbd, label: "`lifecycle { create_before_destroy = true }` on the Deployment: the new name can exist alongside the old one, and the Service selects both"}
        - {id: moved, label: "A `moved` block from the old name to the new one"}
        - {id: target, label: "Apply the rename with `-target`"}
      answer: cbd
      explanation: "Create-before-destroy works here because the new Deployment has a different name and can coexist with the old one while both match the Service selector. `moved` only renames the Terraform state address; Kubernetes still sees a new `metadata.name`, so it is still a replacement."
---

When you change a resource in Terraform, the plan chooses one of two actions:

- **In-place update (`~`):** the API allows modifying the field on the existing
  object. For a Deployment image bump, Kubernetes performs a rolling update and
  keeps old pods serving until new pods are ready.
- **Replacement (`-/+`):** the API treats the changed field as immutable (for
  example, a Deployment's `metadata.name` or `spec.selector`). Terraform flags
  the attribute with `# forces replacement` and, **by default, destroys the old
  object before creating the new one**.

For a Deployment behind a Service, destroy-then-create deletes every running
pod first. Until the replacement Deployment starts new pods and they pass
readiness, the Service has zero endpoints and the OpenShift router returns
`503` to users.

## Avoiding replacement downtime with `create_before_destroy`

When the replacement object can safely coexist with the old one—such as a
Deployment rename where both Deployments' pods match the same Service
selector—you can invert the order with a `lifecycle` block:

```hcl
resource "kubernetes_deployment_v1" "web" {
  # ...
  lifecycle {
    create_before_destroy = true # create replacement and wait for rollout, then destroy old
  }
}
```

Note that a `moved` block solves a different problem: `moved` only renames a
resource's address inside Terraform state. If the object's `metadata.name` in
Kubernetes changes, Terraform still must replace it.

> [!NOTE]
> `create_before_destroy = true` only works when the old and new objects do not
> collide on a unique name or port. For a Deployment rename, the old and new
> names differ, so both Deployments can run side by side during the cutover.

## Run the experiment

This experiment drives two CI releases against kestrel's production `shop`
while the lab probes the shop Route every second and charts 10-second rolling
availability (steady-state threshold: **99%**):

1. **Baseline (30 s)**, followed by the **2.0 image release**;
2. **80 s later**, a **rename** of the shop Deployment to `storefront` to match
   a naming standard;
3. **Recovery (40 s)**.

**Hypothesis:** the shop stays at or above 99% availability through both
releases.

Press **Start experiment** and watch the availability chart. When the run
finishes, open the investigation console, list the CI commits with
`git log --oneline`, and inspect the two plan/apply logs with
`cat ci/runs/NNNN.log` to compare what Terraform did in each release before
answering the questions below.

