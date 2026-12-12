---
title: Payments can't read its files
summary: "Payments pods crash with Permission denied on /data since this morning. Nobody deployed payments."
kind: incident
stage: capstone
minutes: 15
concepts: [projects-namespaces, controller-owned-fields, scc-admission]
assumes: [openshift/project-annotations]
sources:
  - target/openshift-api/security/v1/consts.go#UIDRangeAnnotation
incident:
  duration_s: 900
  steady_state: {query: "availability:payments:10", label: "payments availability (10 s)"}
  timeline:
    - {at: {min: 60, max: 180}, fault: true, set: {"ci-apply:namespace-labels": {}}}
    - {after: 40, set: {"pod-restart:payments": {}}}
hints:
  - "Start at the failing workload: check `oc logs -n kestrel-payments deploy/web` for the exact error and inspect the pod's runtime identity with `oc get pods -n kestrel-payments -o yaml | grep -i runAsUser`."
  - "Compare the UID the running pod is using with the namespace's `openshift.io/sa.scc.uid-range` annotation (`oc get ns kestrel-payments -o yaml`) and the ownership reported on `/data`."
  - "Nobody deployed payments, so widen your timeline to platform CI: list `ci/runs/` and read every run log from this morning in full—look for any diff on namespace annotations, not just the commit titles."
quiz:
  questions:
    - id: start
      kind: time
      prompt: When did the change that broke payments reach the cluster? (to the minute)
      tolerance_s: 90
      hint: Payments failed when its pod restarted, but the cause landed earlier. Look at when CI applied.
    - id: cause
      prompt: Why does the new payments pod get Permission denied?
      options:
        - {id: uid, label: "It runs as a UID from a new range, and the ledger file belongs to the old UID"}
        - {id: full, label: "The volume is full"}
        - {id: image, label: "A new image runs as a different user"}
        - {id: readonly, label: "The volume was remounted read-only"}
      answer: uid
      explanation: "Under OpenShift's `restricted-v2` SCC, admission assigns each new pod the first UID from its namespace's `openshift.io/sa.scc.uid-range` annotation. Running pods keep their original UID until they restart, so the break stays hidden until a restart happens; once the replacement pod starts under the new UID, the persistent ledger file on `/data` is still owned by the old UID and rejects access."
    - id: change
      prompt: Which change made OpenShift assign a new UID range?
      options:
        - {id: labels, label: "\"Label namespaces with their cost center\": its provider tidy-up dropped `ignore_annotations`, so the apply removed OpenShift's SCC annotations from every namespace"}
        - {id: label-only, label: "Adding a label to a namespace always assigns a new range"}
        - {id: person, label: "Someone edited the payments namespace by hand"}
      answer: labels
      explanation: "Because the namespace resource declares `metadata.annotations`, Terraform assumes ownership of the whole annotations map. Dropping `ignore_annotations` caused Terraform to treat OpenShift's controller-owned `openshift.io/sa.scc.*` annotations as drift and delete them (`-> null`), prompting OpenShift's admission controller to allocate a brand-new UID range for every affected namespace."
    - id: evidence
      kind: evidence
      prompt: "Show it: a command whose output proves Terraform removed the UID range annotation."
      expect_regex: 'openshift\.io/sa\.scc\.uid-range"?\s*=\s*"[0-9]+/[0-9]+"\s*->\s*null'
      hint: "The CI logs are in `ci/runs/`: `grep -rn uid-range ci/runs` searches them all (the console doesn't expand `*`)."
      explanation: "The `- \"openshift.io/sa.scc.uid-range\" = ... -> null` line in the CI log is the causal link for the postmortem: it proves the platform apply stripped OpenShift's annotation well before the pod restart surfaced the failure."
    - id: fix
      prompt: What fixes it, and keeps it fixed?
      options:
        - {id: both, label: "Restore `ignore_annotations` for OpenShift's annotations, then repair the data's ownership (a one-off Job, or an fsGroup the files share)"}
        - {id: revert, label: "Revert the labels commit; the old range comes back"}
        - {id: anyuid, label: "Grant payments the anyuid SCC and run as root"}
      answer: both
      explanation: "A `git revert` will not restore the old UID range because OpenShift allocates new ranges monotonically from its pool. You must first restore `ignore_annotations` (so Terraform stops fighting OpenShift's controller-owned fields), then fix ownership on `/data` with a one-off `chown` Job or a shared `fsGroup`. Granting `anyuid` and running as root masks the bug while widening the blast radius of any future compromise."
---

**From `#payments-oncall`, 10:42:** *"Payments pods are crash-looping with `Permission denied` on `/data` since this morning. Nobody deployed payments, and the container image hasn't changed in weeks."*

The `web` Deployment in `kestrel-payments` opens and writes a ledger file on a persistent volume mounted at `/data` before it begins serving requests. The chart tracks payments' availability through the OpenShift router in 10-second windows.

Your investigation console opens inside a checkout of `kestrel-platform` with a read-only identity. You can run `git log`, `git show`, `cat ci/runs/<id>.log`, `grep -rn ... ci/runs`, `terraform plan -var-file=prod.tfvars`, `terraform state list`, `oc get`, `oc describe`, `oc logs`, and `jq`. Nothing you run can mutate the cluster or state.

**How to investigate:** Start with the failing pod's logs and runtime spec, then line up timestamps between the availability drop, the pod's restart time, and every platform CI run in `ci/runs/`. Remember that a cluster change can land quietly before a workload restarts and feels it.

Press **Start incident**. Everything begins healthy, and the fault arrives at a random point in the first few minutes. Trace the full chain of events and answer the questions while it runs.
