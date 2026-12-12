# Deploying on OpenShift

The chart in [`deploy/helm/benchtop`](../deploy/helm/benchtop) deploys the whole site
with every live course into one namespace. Its README lists every value; this page
covers the steps and the main decisions.

## 1. Build and push the image

```sh
docker build -t registry.example.com/benchtop/benchtop:1.0.0 .
docker push registry.example.com/benchtop/benchtop:1.0.0
```

Building the image runs `python -m benchtop validate`, so broken course content
never reaches the cluster. Behind a TLS-intercepting proxy, pass its CA with
`--secret id=ca_bundle,src=ca.pem`. Clusters without Docker Hub access set
`rabbitmq.imagePrefix` (and the backend image values) to a mirror.

## 2. Install

```sh
oc new-project benchtop
helm install benchtop deploy/helm/benchtop -n benchtop \
  --set image.repository=registry.example.com/benchtop/benchtop --set image.tag=1.0.0 \
  --set route.host=benchtop.apps.example.com
```

Then sign in with LDAP (`api.auth.mode=ldap` and `api.ldap.*`, with the bind password in
a Secret: see `ci/ldap-values.yaml`), or use local accounts with a bootstrap admin.
See [auth.md](auth.md).

## What runs, and how it stays safe for many users

- **Arbitrary UIDs.** No `runAsUser` or `fsGroup` is set, so the `restricted-v2` SCC
  applies. The image keeps writable paths group-0 writable.
- **The runner** runs learner code without a service-account token. NetworkPolicies
  let it reach only the api (8000), the Collector (4317/4318), the shop (8080) and
  RabbitMQ (5672).
- **The controller** is the only pod with API access: a namespaced Role for pods,
  exec, logs, StatefulSet scale, Services, ConfigMaps and PVCs. Faults use scaling,
  signals and labels; a deny-all NetworkPolicy matches `benchtop.dev/net=isolated`
  for network partitions. Sandbox clusters are owned by the controller Deployment,
  so uninstalling removes them.
- **Shared scenarios** (the shop and the order pipeline) are shared by everyone.
  Faults expire after `BENCHTOP_FAULT_TTL`, and `api.auth.scenarioControl=admins` limits
  who can inject them.
- **Postgres** holds users, progress and chosen paths: bundled or external
  (`postgres.mode`).

## Choosing what to run

- `courses.observability.enabled` / `courses.rabbitmq.enabled`: turn a course and its
  infrastructure on or off. Planned courses cost nothing.
- `courses.observability.backends`: the OpenTelemetry backends (victoriametrics,
  jaeger, victorialogs, elastic). Each backend can be bundled or external.
- `backendRoutes.expose`: which consoles (Grafana, Jaeger, ...) get their own Route so
  lesson links open them.

## Known limits

- One release per namespace: the RabbitMQ node names `rmq1..3` are fixed by the course.
- The bundled RabbitMQ uses `guest`/`guest` inside the namespace; it is not exposed.
- On some network plugins, connections already open when a node is "disconnected"
  can survive the NetworkPolicy change.
