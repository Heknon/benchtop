---
title: The image that wants root
summary: Read why OpenShift refuses a pod that asks for root, and fix it either by running as an arbitrary UID or by granting a ServiceAccount the nonroot-v2 SCC.
kind: config
stage: failure
minutes: 12
concepts: [scc-admission, rbac, data-sources]
assumes: [openshift/deploy-app]
sources:
  - target/openshift-api/security/v1/types.go#SecurityContextConstraints
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_role_binding_v1.go#resourceKubernetesRoleBindingV1
runtime: {timeout: 240}
commands:
  - oc get events -n {ws}-reports --sort-by=.lastTimestamp
  - oc get pods -n {ws}-reports -o custom-columns=NAME:.metadata.name,SCC:.metadata.annotations.openshift\.io/scc,UID:.spec.containers[0].securityContext.runAsUser
  - oc describe scc nonroot-v2
checks:
  - id: running
    type: k8s
    title: Two report pods are available
    kind: deployment
    namespace: "{ws}-reports"
    name: reports
    expect: {status.availableReplicas: 2}
    events: true
    hint: "`oc get events -n {ws}-reports`: *unable to validate against any security context constraint ... runAsUser: Invalid value: 0*."
  - id: not-root
    type: k8s
    title: The pods were admitted by a non-root SCC
    kind: pod
    namespace: "{ws}-reports"
    selector: app=reports
    expect: {'metadata.annotations["openshift.io/scc"]': {in: [restricted-v2, nonroot-v2]}}
    count: {min: 2}
  - id: consistent
    type: probe
    title: The UID matches the SCC
    run: |
      for p in $(oc get pods -n $WS-reports -l app=reports -o name); do
        scc=$(oc get $p -n $WS-reports -o jsonpath='{.metadata.annotations.openshift\.io/scc}')
        uid=$(oc exec -n $WS-reports $p -- id -u)
        echo "$p scc=$scc uid=$uid"
        [ "$uid" != 0 ] || exit 1
        if [ "$scc" = nonroot-v2 ]; then [ "$uid" -lt 1000000000 ] || exit 1; fi
      done
    fail: A pod runs as root, or claims nonroot-v2 while using a project-range UID.
hints:
  - "The Deployment is accepted, but its ReplicaSet fails to create pods. Run `oc get events -n {ws}-reports --sort-by=.lastTimestamp` to see the exact SCC rejection."
  - "The default `restricted-v2` SCC assigns each pod a UID from the project's `uid-range` and forbids `runAsUser: 0`. Because this httpd image works with any UID, removing `run_as_user = 0` is the simplest fix."
  - "If you need a fixed non-root UID (such as `1001`), create a `kubernetes_service_account_v1`, bind it to ClusterRole `system:openshift:scc:nonroot-v2` with a `kubernetes_role_binding_v1`, set `service_account_name` on the pod spec, and add `depends_on` for the RoleBinding."
---

OpenShift enforces pod security through **SecurityContextConstraints (SCCs)**.
Whenever a pod is created, OpenShift checks it against the SCCs that its
ServiceAccount (or the user creating it) is permitted to `use`, admits the pod
under the most restrictive matching SCC, and records that SCC in the pod's
`openshift.io/scc` annotation.

| SCC | Allowed UIDs | Who may use it |
|---|---|---|
| `restricted-v2` | Arbitrary UID from the project's `uid-range` annotation; no root | Every authenticated ServiceAccount (default) |
| `nonroot-v2` | Any non-zero UID the pod explicitly requests | Only ServiceAccounts granted it via RBAC |
| `anyuid`, `privileged` | Anything, including UID 0 (root) | Cluster administrators only |

## Why `run_as_user = 0` stalls the rollout

The starter Deployment asks for `run_as_user = 0`. No SCC available to the
default ServiceAccount permits root, so the ReplicaSet fails to create pods
with *"unable to validate against any security context constraint ...
runAsUser: Invalid value: 0"*. Just like a quota failure, the Deployment object
itself succeeds while Terraform times out waiting for available pods—the real
diagnostic is in `oc get events -n {ws}-reports`.

## Two production-safe fixes

1. **Let `restricted-v2` assign an arbitrary UID.** Most container images that
   claim to "need root" do not—images built for OpenShift (such as UBI-based
   images and this lab's `httpd` image) only require group-writable directories
   owned by GID `0`. Remove `run_as_user = 0`, and `restricted-v2` runs the
   container safely with a UID from the namespace's range.
2. **Pin a fixed non-root UID with `nonroot-v2`.** When legacy software or
   shared storage requires a consistent UID across restarts (for example,
   `1001`), create a dedicated ServiceAccount, bind it to OpenShift's built-in
   `system:openshift:scc:nonroot-v2` ClusterRole, and reference it from the
   Deployment:

```hcl
resource "kubernetes_service_account_v1" "worker" {
  metadata {
    name      = "worker"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
}

resource "kubernetes_role_binding_v1" "worker_nonroot" {
  metadata {
    name      = "worker-nonroot-v2"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
  role_ref {
    api_group = "rbac.authorization.k8s.io"
    kind      = "ClusterRole"
    name      = "system:openshift:scc:nonroot-v2"
  }
  subject {
    kind      = "ServiceAccount"
    name      = kubernetes_service_account_v1.worker.metadata[0].name
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
}
```

Then set `service_account_name = kubernetes_service_account_v1.worker.metadata[0].name`
on the pod spec, configure `security_context` with `run_as_user = 1001`,
`run_as_non_root = true`, and `allow_privilege_escalation = false`, and add
`depends_on = [kubernetes_role_binding_v1.worker_nonroot]` so pods are not
admitted before the RBAC grant exists.

> [!CAUTION]
> Never grant `anyuid` or `privileged` just to make an SCC error disappear.
> Allowing UID 0 weakens container isolation for the entire ServiceAccount and
> is blocked by policy in most production clusters.

Notice that if you ever need to inspect a cluster-created object Terraform does
not manage—such as a namespace's built-in `default` ServiceAccount—you can read
it with a **data source** (`data "kubernetes_service_account_v1"`).

## Do it

The starter creates namespace `{ws}-reports` and a 2-replica `reports`
Deployment that fails admission because of `run_as_user = 0`.

1. Press **Run** and inspect `oc get events -n {ws}-reports --sort-by=.lastTimestamp`
   to confirm the SCC rejection.
2. Fix the Deployment using either approach: drop `run_as_user = 0` to run
   under `restricted-v2`, or create a ServiceAccount bound to
   `system:openshift:scc:nonroot-v2` and run as a fixed non-zero UID such as
   `1001`.
3. Press **Run**, then verify with the `oc get pods` command that both pods are
   running non-root under `restricted-v2` or `nonroot-v2`.

