---
title: The plan that never goes clean
summary: Find the annotations OpenShift adds to every namespace, see the plan that would delete them, and tell the provider to leave them alone.
kind: config
stage: failure
minutes: 10
concepts: [projects-namespaces, controller-owned-fields]
assumes: [openshift/provider-auth]
sources:
  - target/terraform-provider-kubernetes/kubernetes/provider.go:198
  - target/openshift-api/security/v1/consts.go#UIDRangeAnnotation
run: terraform plan -input=false
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
    - for i in $(seq 30); do r=$(oc get namespace $WS-payments -o jsonpath='{.metadata.annotations.openshift\.io/sa\.scc\.uid-range}'); [ -n "$r" ] && break; sleep 1; done; echo "$r" > .lab/uid-range.orig; echo "uid range $r"
  clean: true
commands:
  - oc get namespace {ws}-payments -o yaml
  - terraform plan
checks:
  - id: clean
    type: plan
    title: A plan right after apply is clean
    no_changes: true
    hint: "The plan removes `openshift.io/sa.scc.*` and `security.openshift.io/*` annotations. Tell the provider to ignore them: `ignore_annotations` in the `provider` block takes regular expressions."
  - id: still-managed
    type: probe
    title: Terraform still manages the team annotation
    run: sed -i '/kestrel.io\/team/s/"payments"/"payments-v2"/' main.tf && terraform plan -input=false -no-color 2>&1 | grep -q 'kestrel.io/team.*-> "payments-v2"'
    fail: "After changing `kestrel.io/team` in the configuration, the plan doesn't show it. Ignore only OpenShift's annotations, not the whole map (`ignore_changes = [metadata[0].annotations]` gives up on yours too)."
  - id: uid-range
    type: probe
    title: The namespace kept its UID range
    run: test "$(oc get namespace $WS-payments -o jsonpath='{.metadata.annotations.openshift\.io/sa\.scc\.uid-range}')" = "$(cat ../uid-range.orig)"
    fail: "The namespace's `openshift.io/sa.scc.uid-range` changed: an apply removed it and OpenShift assigned a new range. Pods now run as different UIDs, and files they wrote before belong to someone else. Reset, and fix the plan before applying."
hints:
  - "Run `oc get namespace {ws}-payments -o yaml` and compare its live `metadata.annotations` with the two `kestrel.io/*` keys in `main.tf`."
  - "Add `ignore_annotations = [\"^openshift\\\\.io/sa\\\\.scc\\\\.\", \"^security\\\\.openshift\\\\.io/\"]` inside `provider \"kubernetes\"`. Escape literal dots for regex, and double each backslash for HCL strings."
  - "Do not run `terraform apply` until the plan is clean: applying the starter strips the SCC annotations and forces OpenShift to allocate a brand-new UID range."
---

Every `terraform plan` reconciles three sources of truth: your configuration,
your state file, and the live object returned by the Kubernetes API. When the
API returns fields your configuration never asked for, the provider must decide
whether they count as drift. For `metadata.annotations` on typed resources, the
`kubernetes` provider treats the map as **authoritative**—any key present on
the cluster but missing from your HCL is planned for removal.

## What OpenShift writes on every namespace

The moment a namespace is created on OpenShift, cluster controllers stamp it
with security annotations that govern how pods run inside it:

```yaml
metadata:
  annotations:
    openshift.io/sa.scc.mcs: s0:c27,c19
    openshift.io/sa.scc.supplemental-groups: 1000730000/10000
    openshift.io/sa.scc.uid-range: 1000730000/10000
    security.openshift.io/MinimallySufficientPodSecurityStandard: restricted
```

On the very next plan, Terraform sees four keys in the cluster that are not in
your `kubernetes_namespace_v1` block and proposes deleting all four.

> [!CAUTION]
> A perpetually dirty plan is not harmless noise—sooner or later someone or a
> CI job applies it. When Terraform strips `openshift.io/sa.scc.uid-range`,
> OpenShift immediately allocates a **new** UID range for the namespace. Existing
> pods keep running until their next restart or rollout, at which point they
> boot under a different UID and fail with `Permission denied` on files they
> previously wrote to persistent volumes.

## Filtering cluster-owned keys with `ignore_annotations`

Instead of letting Terraform fight OpenShift's controllers, tell the provider
which annotation keys belong to the cluster:

```hcl
provider "kubernetes" {
  ignore_annotations = [
    "^openshift\\.io/sa\\.scc\\.",   # matches all openshift.io/sa.scc.* keys
    "^security\\.openshift\\.io/",   # matches security.openshift.io/* keys
  ]
  ignore_labels = []                 # same mechanism, for cluster-managed labels
}
```

Each entry is a regular expression matched against annotation keys across every
resource managed by that provider. Two syntax details trip people up:

- **Anchor with `^`** so the pattern only matches keys starting with that
  prefix.
- **Double-escape dots (`\\.`)**: inside an HCL double-quoted string, `\\`
  produces a single `\` for the regex engine, so `\\.` matches a literal `.`
  rather than any character.

Avoid reaching for `lifecycle { ignore_changes = [metadata[0].annotations] }`
on the namespace resource. That tells Terraform to ignore the *entire* map,
which means future edits to annotations you do own—like `kestrel.io/team` or
`kestrel.io/owner`—will silently stop being applied.

From this lesson onward, every starter's `provider "kubernetes"` block includes
these two `ignore_annotations` patterns.

## Do it

The lab already applied `{ws}-payments` and recorded its original UID range.
**Run** executes `terraform plan` (not apply) so you can iterate safely.

1. Press **Run** and inspect the diff, then run `oc get namespace {ws}-payments -o yaml`
   to see the live cluster annotations.
2. Configure `ignore_annotations` on `provider "kubernetes"` so OpenShift's SCC
   and pod-security annotations are ignored while `kestrel.io/team` and
   `kestrel.io/owner` remain managed.
3. Press **Run** again to confirm the plan reports zero changes—without
   applying the broken starter or changing the namespace's UID range.

