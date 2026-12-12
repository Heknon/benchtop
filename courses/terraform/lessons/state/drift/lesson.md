---
title: "Drift: who changed it?"
summary: Find changes made outside Terraform with a refresh-only plan, accept the one that should stay, and revert the one that shouldn't.
kind: task
stage: failure
minutes: 10
concepts: [drift, core-workflow]
assumes: [state/surgery]
sources:
  - target/terraform/internal/command/jsonformat/diff.go
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
  lab:
    - oc patch configmap limits -n {ws}-payments --type merge -p '{"data":{"max_connections":"200"}}'
    - oc label namespace {ws}-payments kestrel.io/tier=bronze --overwrite
  clean: true
commands:
  - terraform plan -refresh-only
  - terraform apply -refresh-only
  - oc get configmap limits -n {ws}-payments -o yaml
checks:
  - id: kept
    type: k8s
    title: "`max_connections` stays at 200"
    kind: configmap
    namespace: "{ws}-payments"
    name: limits
    expect: {data.max_connections: "200"}
    hint: "A plain `terraform apply` would set it back to 100. Change the configuration to 200, so code and cluster agree."
  - id: in-code
    type: files
    title: The configuration says 200 too
    path: main.tf
    regex: 'max_connections\s*=\s*"200"'
    fail: "Write the accepted change into `main.tf`, or the next apply undoes it."
  - id: reverted
    type: k8s
    title: The namespace is gold again
    kind: namespace
    name: "{ws}-payments"
    expect: {'metadata.labels["kestrel.io/tier"]': gold}
    hint: The label was a mistake. An apply with the configuration as written puts it back.
  - id: refresh-only
    type: console
    title: You looked at the drift with `-refresh-only`
    regex: terraform (plan|apply)\b.*-refresh-only
    hint: "`terraform plan -refresh-only` shows only what changed outside Terraform, without mixing in changes from your code."
  - id: clean
    type: plan
    title: Code, state and cluster agree
    no_changes: true
hints:
  - "Run `terraform plan -refresh-only` first to see every attribute that changed in the cluster outside Terraform."
  - "`terraform apply -refresh-only` updates the state file to match the cluster without changing live objects, but you still must update `main.tf` for any change you want to keep."
  - "Edit `main.tf` to set `max_connections = \"200\"`, leave `kestrel.io/tier = \"gold\"` alone, and run `terraform apply` to revert only the wrong label."
---

**Drift** happens whenever the real world moves out of sync with Terraform's state — an `oc patch` during an incident, a manual label change, or a cluster controller mutating a field.

Every normal `terraform plan` compares three things in two steps: first it **refreshes** state by reading live objects from the API, then it diffs that refreshed reality against your HCL configuration. The problem is that a normal plan blends external drift and your own code edits into one list of `~ update` actions. If an on-call engineer bumped a connection limit overnight, a routine `terraform apply` will silently revert their fix and can bring the outage back.

To isolate what changed outside Terraform without proposing any cluster writes, run a **refresh-only** plan:

```bash
# Show only differences between the last recorded state and the live cluster
terraform plan -refresh-only

# Optionally record those live values into state without touching the cluster
terraform apply -refresh-only
```

`terraform plan -refresh-only` prints an *"Objects have changed outside of Terraform"* section showing the exact before-and-after values for every drifted attribute. Once you can see each external change clearly, decide what to do one attribute at a time:

| Decision | What to do | Result on next `terraform apply` |
|---|---|---|
| **Keep it** (intentional incident fix) | Update your `.tf` code to match the live value | No-op for that attribute; code, state, and cluster agree |
| **Revert it** (accidental or unauthorized edit) | Leave your `.tf` code as-is and apply | Terraform restores the cluster to the declared value |

> [!WARNING]
> Running `terraform apply -refresh-only` only updates the state file — it does **not** edit your `.tf` files. If you want to keep a drifted value, you must also write it into your HCL configuration, otherwise the very next normal `terraform apply` will still revert it.

If the same field keeps drifting back after you revert it, stop reverting and investigate who owns it (for example, an autoscaler or operator). Split ownership needs a lifecycle or ownership decision, covered in the OpenShift track.

## Do it

Your workspace already manages namespace `{ws}-payments` (`kestrel.io/tier = "gold"`) and ConfigMap `limits` (`max_connections = "100"`), and two manual changes were made in the cluster overnight.

1. Run `terraform plan -refresh-only` in the console to inspect both drifted fields without touching the cluster.
2. Keep the incident fix: update `max_connections` to `"200"` in `main.tf`.
3. Revert the accidental label change: leave `kestrel.io/tier = "gold"` in `main.tf` and run `terraform apply`.
4. Verify with `terraform plan` that code, state, and cluster agree with zero changes.

