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
  --set route.host=benchtop.apps.example.com \
  --set courses.terraform.appsDomain=apps.example.com
```

Installing needs cluster-admin while the Terraform course is on (see below); set
`courses.terraform.enabled=false` to install with namespace rights only.

Then sign in with LDAP (`api.auth.mode=ldap` and `api.ldap.*`, with the bind password in
a Secret: see `ci/ldap-values.yaml`), or use local accounts with a bootstrap admin.
See [auth.md](auth.md).

## What runs, and how it stays safe for many users

- **Arbitrary UIDs.** No `runAsUser` or `fsGroup` is set, so the `restricted-v2` SCC
  applies. The image keeps writable paths group-0 writable.
- **The runner** runs learner code without a service-account token. NetworkPolicies
  let it reach only the api (8000, and 7481 for the S3 request tap), the Collector
  (4317/4318), the shop (8080) and RabbitMQ (5672). Learner S3 code reaches the object
  store only through the tap.
- **The controller** is the only pod with API access: a namespaced Role for pods,
  exec, logs, StatefulSet scale, Services, ConfigMaps and PVCs. Faults use scaling,
  signals and labels; a deny-all NetworkPolicy matches `benchtop.dev/net=isolated`
  for network partitions. Sandbox clusters are owned by the controller Deployment,
  so uninstalling removes them.
- **The Terraform course** runs learners' Terraform against this cluster. The engine
  (in the api pod) holds a token for the `<release>-terraform-admin` ServiceAccount,
  bound to `courses.terraform.clusterRole` (cluster-admin by default). With it, at
  start, it applies `courses/terraform/deploy/cluster/bootstrap.yaml`: namespaces
  `tf-lab-system` and `tf-lab-workspaces`, a ClusterRole for workspace ServiceAccounts
  and a ValidatingAdmissionPolicy that lets a workspace's ServiceAccount touch only
  projects named `<ws>-*`. Each learner gets a workspace (`u` + a hash of their user
  id): a directory on the workspaces PVC and a ServiceAccount `ws-<ws>`. Commands run
  in **terraform-runner** with that workspace's kubeconfig only: no token of its own,
  and a NetworkPolicy allowing the API server, the routers and workspace pods.
  The incident lessons run the kestrel platform in projects `kestrel-*`.
- **Images lessons deploy** are named `localhost/kestrel/web:<tag>`, as MicroShift
  tags them. On OpenShift a BuildConfig builds them into ImageStream `kestrel-web`
  (`courses.terraform.images.build`), and `courses.terraform.images.mirrorSet=true`
  adds an ImageTagMirrorSet redirecting the `localhost/kestrel/web` pulls there. The
  Machine Config Operator rolls a mirror set out to every node, draining them, so it
  is off by default: turn it on for a lab cluster, or mirror by hand.
- **The S3 course** runs `s3store`, a single-node Ceph cluster from the upstream
  `quay.io/ceph/ceph` image, with every capability dropped and no privilege escalation.
  The lab has only been run as root inside the container; under the default
  `restricted-v2` SCC it gets an arbitrary UID instead, which is untested. If it fails
  to start there, grant the pod's ServiceAccount `anyuid`. Its data is held in
  the OSD's memory, up to `courses.s3.store.memstoreBytes` (a full store needs about 1.8
  times that in the pod's memory limit), and is lost when the pod restarts;
  runs and docshare recreate what they need. The gateway's admin keys are generated once
  into the `<release>-s3` Secret.
- **Shared scenarios** (the shop, the order pipeline and docshare) are shared by everyone.
  Faults expire after `BENCHTOP_FAULT_TTL`, and `api.auth.scenarioControl=admins` limits
  who can inject them.
- **Postgres** holds users, progress and chosen paths: bundled or external
  (`postgres.mode`).

## Choosing what to run

- `courses.observability.enabled` / `courses.rabbitmq.enabled` / `courses.terraform.enabled` / `courses.s3.enabled`:
  turn a course and its infrastructure on or off. Planned courses cost nothing.
- `courses.terraform.workspaces`: the workspaces PVC. It needs `ReadWriteMany` storage
  when the api and terraform-runner pods can land on different nodes.
- `courses.observability.backends`: the OpenTelemetry backends (victoriametrics,
  jaeger, victorialogs, elastic). Each backend can be bundled or external.
- `backendRoutes.expose`: which consoles (Grafana, Jaeger, ...) get their own Route so
  lesson links open them.

## Known limits

- The Terraform course's cluster-scoped names (`tf-lab-*`, the admission policy) are
  fixed, so one Benchtop release per cluster may run it.
- The Terraform lab was built and verified against MicroShift. Its Helm path (admin
  ServiceAccount, in-cluster image builds, the mirror set, the router URL) renders and
  lints but has not yet been run on a full OpenShift cluster: try it on a lab cluster first.
- One release per namespace: the RabbitMQ node names `rmq1..3` are fixed by the course.
- The S3 lab was built and verified against Ceph 19.2.3 in a container on one machine.
  Its compose and Helm paths render but have not yet been run end to end on a cluster.
- The bundled RabbitMQ uses `guest`/`guest` inside the namespace; it is not exposed.
- On some network plugins, connections already open when a node is "disconnected"
  can survive the NetworkPolicy change.
