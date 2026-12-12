---
title: Deploy an app behind a Route
summary: Add the Service and the Route that make a Deployment reachable through the OpenShift router over HTTPS.
kind: config
stage: happy
minutes: 12
concepts: [routes, rollout-waits]
assumes: [openshift/provider-auth, openshift/project-annotations]
sources:
  - target/openshift-api/route/v1/types.go#RouteSpec
  - target/openshift-api/route/v1/types.go:347
checks:
  - id: deployment
    type: k8s
    title: Two web pods are available
    kind: deployment
    namespace: "{ws}-shop"
    name: web
    expect: {status.availableReplicas: 2}
    events: true
  - id: route
    type: k8s
    title: The router admitted the Route
    kind: route
    namespace: "{ws}-shop"
    name: web
    expect:
      "status.ingress[0].conditions[0].status": "True"
      "spec.tls.termination": edge
    hint: Create the Route with `kubernetes_manifest`; give it `spec.to` (the Service) and `spec.tls.termination = "edge"`.
  - id: https
    type: http
    title: HTTPS through the router serves the shop
    scheme: https
    host: "web-{ws}-shop.{apps}"
    contains: Kestrel shop
    retries: 40  # a new Route can take a while to reach the router
    hint: A 503 means the router found no ready endpoint. `spec.port.targetPort` names a port of the Service, by name or number.
  - id: clean
    type: plan
    title: A second plan is clean
    no_changes: true
hints:
  - "In `kubernetes_service_v1`, `selector = { app = \"web\" }` matches the pod labels, and `port { name = \"http\"  port = 80  target_port = 8080 }` maps Service port 80 to the httpd container's port 8080."
  - "OpenShift `Route` has no typed Terraform resource. Use `kubernetes_manifest` with `apiVersion = \"route.openshift.io/v1\"`, `kind = \"Route\"`, and camelCase keys under `spec`."
  - "Set `port = { targetPort = \"http\" }` in the Route spec to reference the Service's named port—do not pass `80` (the Service port), which causes a 503."
---

A Deployment creates pods, but pods have ephemeral IPs and are unreachable from
outside the cluster. On OpenShift, external HTTPS traffic reaches your app
through a three-hop path:

```text
Client (HTTPS :443)
  -> OpenShift Router (HAProxy, terminates edge TLS)
    -> Service (ClusterIP :80 -> target_port 8080)
      -> Pod (httpd listening on container_port 8080)
```

Each hop links to the next by name or label: the **Route** points to a
**Service**, and the Service's **selector** (`app = "web"`) matches the pods'
labels.

## Wiring the Service

`kubernetes_service_v1` gives your pods a stable virtual IP and DNS name inside
the cluster, mapping its own port (`80`) to the port the container listens on
(`8080`):

```hcl
resource "kubernetes_service_v1" "catalog" {
  metadata {
    name      = "catalog"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    selector = { app = "catalog" }
    port {
      name        = "http" # naming the port lets the Route reference it safely
      port        = 80
      target_port = 8080
    }
  }
}
```

## Exposing it with a Route via `kubernetes_manifest`

`Route` (`route.openshift.io/v1`) is an OpenShift API, not a core Kubernetes
object, so the provider has no typed `kubernetes_route` resource. Instead, use
`kubernetes_manifest`, which submits any Kubernetes or OpenShift object as an
HCL map using the same camelCase field names as YAML (via server-side apply):

```hcl
resource "kubernetes_manifest" "catalog_route" {
  manifest = {
    apiVersion = "route.openshift.io/v1"
    kind       = "Route"
    metadata = {
      name      = "catalog"
      namespace = kubernetes_namespace_v1.shop.metadata[0].name
    }
    spec = {
      to   = { kind = "Service", name = kubernetes_service_v1.catalog.metadata[0].name }
      port = { targetPort = "http" }
      tls = {
        termination                   = "edge"
        insecureEdgeTerminationPolicy = "Redirect"
      }
    }
  }
}
```

Three details matter in production:

- **Edge TLS:** `termination = "edge"` tells HAProxy to terminate HTTPS using
  the router's certificate and forward plain HTTP to the pods. Adding
  `insecureEdgeTerminationPolicy = "Redirect"` automatically redirects `http://`
  requests to `https://`.
- **Default hostnames:** Omit `spec.host` so OpenShift generates
  `<route>-<namespace>.<apps-domain>` (here `web-{ws}-shop.{apps}`). That
  single-label hostname is covered by the router's `*.{apps}` wildcard
  certificate.
- **Rollout waits:** `kubernetes_deployment_v1` defaults to
  `wait_for_rollout = true`, so a green apply guarantees the pods are available,
  not merely accepted by the API server.

> [!WARNING]
> On OpenShift Routes, `spec.port.targetPort` must match either the Service
> port's **name** (`"http"`) or the pod's **target port number** (`8080`)—never
> the Service's external port (`80`). Passing `80` makes the router look for an
> endpoint on port 80 and answer `503 Service Unavailable` even when your pods
> are healthy.

## Do it

The starter already creates namespace `{ws}-shop`, a `site` ConfigMap holding
`index.html`, and a 2-replica `web` Deployment serving on container port 8080.

1. Add a `kubernetes_service_v1` named `web` in `{ws}-shop` that selects
   `app = "web"` and maps port `80` to `target_port = 8080` (with a port name
   such as `"http"`).
2. Add a `kubernetes_manifest` for a `Route` named `web` pointing at that
   Service with `edge` TLS termination and no `spec.host`.
3. Press **Run** and verify that the Deployment has 2 available replicas, the
   Route is admitted, and `https://web-{ws}-shop.{apps}` serves the shop page.

