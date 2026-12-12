---
title: Staging changes showed up in prod
summary: "prod shop is running the staging image with one replica."
kind: incident
stage: capstone
minutes: 12
concepts: [workspaces, saved-plans, provider-aliases]
assumes: [design/env-layout]
sources:
  - target/terraform/internal/command/workspace_select.go#WorkspaceSelectCommand
incident:
  duration_s: 900
  steady_state: {query: "replicas:shop", label: "shop ready replicas"}
  timeline:
    - {at: {min: 60, max: 150}, fault: true, set: {"ci-apply:wrong-varfile": {}}}
hints:
  - "Verify the live workload first: run `oc get deployment web -n kestrel-shop -o jsonpath='{.spec.template.spec.containers[0].image}'` and compare that tag against `prod.tfvars` and `staging.tfvars`."
  - "Check `git log -p prod.tfvars` to see whether prod's variables actually changed, then inspect the invocation headers at the top of each log in `ci/runs/`."
  - "Compare the workspace and `-var-file` arguments in that CI run against `terraform workspace list` and the state Secrets in `tf-state` (`oc get secret -n tf-state`)."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did prod change? (to the minute)
      tolerance_s: 90
    - id: cause
      prompt: How did staging's settings reach prod?
      options:
        - {id: inputs, label: "A release job ran in the `default` (prod) workspace with `-var-file=staging.tfvars`"}
        - {id: image, label: "The 2.0 image was pushed with the wrong tag"}
        - {id: state, label: "The staging and prod states were swapped"}
      answer: inputs
      explanation: "Environment selection was split across two independent CLI inputs—the active Terraform workspace and the `-var-file` flag—with nothing in the configuration verifying that they agreed. When the job ran in `default` (prod's state) with `staging.tfvars`, Terraform cleanly reconciled prod to staging's image tag and replica count."
    - id: evidence
      kind: evidence
      prompt: Show the run that did it.
      expect_regex: 'workspace:\s+default[\s\S]*var-file:\s+staging\.tfvars'
      hint: Every CI log starts with a header naming the workspace and the var file.
      explanation: "Recording the exact workspace and var-file header at the start of every CI run makes cross-environment contamination immediately auditable—even when `git log` shows no commit touching `prod.tfvars`."
    - id: fix
      prompt: Which change makes this mistake impossible, not just less likely?
      options:
        - {id: one, label: "Derive everything from one input: separate `envs/prod` and `envs/staging` root configurations, or pick the var file from `terraform.workspace` inside the config"}
        - {id: review, label: "Ask people to double-check the job's parameters"}
        - {id: lock, label: "Lock the prod state during releases"}
      answer: one
      explanation: "Using a single source of truth—either separate `envs/prod` and `envs/staging` root modules with their own backends, or deriving environment values directly from `terraform.workspace` in HCL—eliminates the mismatched-parameter class of bug altogether. Checklists fail under release pressure, and locking prod state blocks legitimate deploys without validating inputs."
---

**From `#shop-ops`, 11:15:** *"Prod shop is suddenly running the `2.0` image with a single replica. `2.0` is staging's release candidate. Did someone promote it without telling the channel?"*

The `web` Deployment in `kestrel-shop` serves production traffic. The chart tracks `shop ready replicas` in prod so you can see the exact minute capacity shifts.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity: `git log`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `terraform workspace list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can change the platform.

**How to investigate:** Confirm the live image tag and replica count in `kestrel-shop`, check whether any commit in `git log` actually modified `prod.tfvars`, and inspect every CI log in `ci/runs/`—including the execution headers at the top—alongside the Terraform workspaces and state Secrets in `tf-state`.

Press **Start incident**. Wait for the replica count to change on the chart, then trace how staging's settings reached prod.
