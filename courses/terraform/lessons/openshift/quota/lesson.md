---
title: A project with a quota, and the rollout it blocks
summary: Find why a Deployment in a namespace with a ResourceQuota never gets pods, and fix it with a LimitRange and requests that fit.
kind: config
stage: failure
minutes: 10
concepts: [projects-namespaces, quotas-limits]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_resource_quota_v1.go#resourceKubernetesResourceQuotaV1
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_limit_range_v1.go#resourceKubernetesLimitRangeV1
runtime: {timeout: 240}
commands:
  - oc get events -n {ws}-search --sort-by=.lastTimestamp
  - oc describe quota compute -n {ws}-search
  - oc get replicaset -n {ws}-search
checks:
  - id: available
    type: k8s
    title: Three web pods are available
    kind: deployment
    namespace: "{ws}-search"
    name: web
    expect: {status.availableReplicas: 3}
    events: true
    hint: "Read the ReplicaSet's events: `oc get events -n {ws}-search`. With a quota on requests, every container must declare requests, or get them from a LimitRange."
  - id: limitrange
    type: k8s
    title: The project has a LimitRange with container defaults
    kind: limitrange
    namespace: "{ws}-search"
    expect: {'spec.limits[0].defaultRequest.cpu': {absent: false}}
    hint: "`kubernetes_limit_range_v1` with `limit { type = \"Container\"  default_request = {...}  default = {...} }`."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Terraform times out waiting for the Deployment to roll out, but the Deployment itself was accepted. Run `oc get events -n {ws}-search --sort-by=.lastTimestamp` to see why the ReplicaSet cannot create pods."
  - "The event `FailedCreate ... must specify requests.cpu` happens because a ResourceQuota on `requests.cpu` rejects any pod whose containers omit CPU/memory requests."
  - "Add a `kubernetes_limit_range_v1` with `limit { type = \"Container\"  default_request = { cpu = \"100m\", memory = \"128Mi\" }  default = { cpu = \"250m\", memory = \"256Mi\" } }` and add it to the Deployment's `depends_on` so 3 replicas fit within both the request and limit quotas."
---

An OpenShift **project** is a namespace paired with guardrails. Platform teams
typically place two complementary objects in every project:

- A **`ResourceQuota`** caps the project's aggregate resource consumption—here,
  `500m` CPU and `512Mi` memory in *requests*, plus `1` CPU (`1000m`) and `1Gi`
  memory in *limits* across all pods combined.
- A **`LimitRange`** supplies per-container defaults (and optional min/max
  bounds) whenever a pod spec omits explicit `resources`.

## Why the quota silently blocks a Deployment

The moment a `ResourceQuota` tracks `requests.cpu` or `limits.cpu`, Kubernetes
admission enforces a strict rule: **every container in every new pod must
declare those values**, because the quota controller cannot account for an
unstated request.

The trap is *where* the rejection happens. The API server accepts the
`Deployment` object without complaint. One layer down, the `ReplicaSet`
controller tries to create pods, and the API server rejects each pod with a
`FailedCreate` event (`must specify requests.cpu`). From Terraform's point of
view, `kubernetes_deployment_v1` simply waits for `wait_for_rollout` until its
timeout expires: *"Waiting for rollout to finish: 0 of 3 updated replicas are
available"*. (The starter sets `timeouts` to `60s`; the default is 10 minutes.)

## Supplying container defaults with `LimitRange`

Rather than forcing every Deployment manifest to repeat boilerplate requests,
add a `kubernetes_limit_range_v1` so admission fills in defaults automatically:

```hcl
resource "kubernetes_limit_range_v1" "defaults" {
  metadata {
    name      = "defaults"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
  spec {
    limit {
      type = "Container"
      default_request = { # applied when container.resources.requests is omitted
        cpu    = "100m"
        memory = "128Mi"
      }
      default = {         # applied when container.resources.limits is omitted
        cpu    = "250m"
        memory = "256Mi"
      }
    }
  }
}
```

Notice the Kubernetes naming quirk: `default_request` sets default
**requests**, while `default` sets default **limits**.

> [!WARNING]
> Both requests **and** limits must fit the quota across all replicas. Three
> pods with `200m` CPU requests total `600m`, exceeding the `500m` quota so the
> third pod is rejected. Likewise, three pods with `500m` CPU limits total
> `1500m`, exceeding the `1` CPU (`1000m`) limit cap. Also include the
> `LimitRange` in the Deployment's `depends_on` so Terraform creates it before
> pods are scheduled.

## Do it

The starter creates namespace `{ws}-search`, a `compute` ResourceQuota (`500m`
/ `512Mi` requests, `1` / `1Gi` limits), and a 3-replica `web` Deployment with
no container resource requests.

1. Press **Run** first and let the 60 s rollout timeout fire, then run
   `oc get events -n {ws}-search --sort-by=.lastTimestamp` and
   `oc describe quota compute -n {ws}-search` to read the admission error.
2. Add a `kubernetes_limit_range_v1` with container `default_request` and
   `default` values sized so all 3 replicas fit comfortably inside the quota,
   and list it in the Deployment's `depends_on`.
3. Press **Run** again and verify that all 3 replicas become available and a
   subsequent plan is clean.

