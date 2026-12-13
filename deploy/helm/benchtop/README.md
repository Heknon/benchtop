# Benchtop Helm chart

Deploys Benchtop, a hands-on course site, for many users on OpenShift (or plain Kubernetes).

| Component | Kind | Notes |
|---|---|---|
| `api` | Deployment (1 replica) | Site, lessons, auth. Image `benchtop`, role `api`. |
| `runner` | Deployment | Runs learner code. Role `runner`. Locked down by a NetworkPolicy. |
| `controller` | Deployment + Role | Role `controller`, `BENCHTOP_CONTROLLER_DRIVER=kubernetes`. Scales the rmq StatefulSets and creates the sandbox/perf pods. |
| `shop` | Deployment | Observability course scenario. |
| `orders`, `billing`, `shipping`, `email`, `reporting` | Deployments | RabbitMQ course pipeline. |
| `rmq1`–`rmq3` | StatefulSets + headless Services | RabbitMQ course cluster. |
| `s3store` | Deployment (1 replica, RAM-backed) | S3 course object store: a single-node Ceph cluster with the object gateway on 7480. Its data is lost when the pod restarts. |
| `docshare` | Deployment | S3 course scenario: five services in one process. |
| `kafka-ctl1`–`3`, `kafka1`–`3` | StatefulSets (1 replica each) + headless Services | Kafka course KRaft cluster: three controllers (quorum port 9093, reachable only from the Kafka nodes) and three brokers (9092 SASL, 9094 SASL_SSL). The Service names are fixed, so use one release per namespace. |
| `kafka-connect`, `kafka-registry`, `kafka-orders` | Deployments | Kafka Connect (FileStream connectors), the Apicurio schema registry and the order platform (the incidents' scenario). Connect, the API and the platform share the `kafka-files` volume. |
| `kafka-controller` | Deployment + Role | Stops and starts brokers for the failure lessons by scaling their StatefulSets. Its own ServiceAccount may only scale StatefulSets and delete pods. |
| `redislab` | Deployment (1 replica) + headless Service | Redis course lab: role `redislab` on 8090. Starts real `redis-server`/`redis-sentinel` processes per run, each behind a TCP tap (21000-23999; real nodes on 24000-27999), reached on the pod's address. Sandboxes are lost when the pod restarts. |
| `gigtix` | Deployment | Redis course scenario: the ticketing site and its own Sentinel-managed Redis, on 8095. |
| `collector`, `victoriametrics`, `grafana`, `jaeger`, `victorialogs`, … | Deployments | Shared observability stack. Grafana has dashboards for each course. VictoriaMetrics scrapes rmq on 15692, the S3 request tap (api:7481), the Kafka exporter (api:8000/api/kafka/metrics), kafka-orders and gigtix (8095). |
| `postgres` | StatefulSet | Bundled database, or point to an external one. |

Planned courses (kubernetes) need no workloads.

## Install on OpenShift

```bash
oc new-project benchtop
helm install benchtop deploy/helm/benchtop -n benchtop \
  --set route.host=benchtop.apps.example.com
```

- Leave `route.host` empty to let the router pick a host.
- Routes use edge TLS and redirect plain HTTP.
- No `runAsUser` or `fsGroup` is set, so the `restricted-v2` SCC assigns UIDs.
- Use `oc get route` to find the URL.

### One release per namespace

The Erlang node names `rabbit@rmq1..3` are fixed in the lessons and the pipeline code. So the headless Services are literally named `rmq1`, `rmq2` and `rmq3`. Install at most one release in each namespace.

### Sign-in with LDAP / Active Directory

```bash
oc create secret generic benchtop-ldap --from-literal=bind-password='…'
```

```yaml
api:
  auth:
    mode: ldap
  ldap:
    url: ldaps://ad.example.com:636
    bindDn: CN=svc-benchtop,OU=Service Accounts,DC=example,DC=com
    existingSecret: benchtop-ldap      # key: bind-password
    userBase: OU=People,DC=example,DC=com
    userFilter: (sAMAccountName={username})
    usernameAttr: sAMAccountName
    adminGroup: CN=benchtop-admins,OU=Groups,DC=example,DC=com
    requiredGroup: ""                  # set to restrict who may sign in
    caBundle: {name: corp-ca, kind: ConfigMap, key: ca-bundle.crt}
```

You can set `api.ldap.bindPassword` instead. The chart then creates `<release>-ldap` for it. See `ci/ldap-values.yaml` for a complete example.

The auth modes (`api.auth.mode`) are:
- `auto` (default): LDAP when `api.ldap.url` is set, otherwise local accounts.
- `accounts`: local accounts. `api.auth.signup` says whether anyone may sign up (`open`) or only admins create accounts (`closed`).
- `ldap`: directory sign-in. Needs `api.ldap.url` and `api.ldap.userBase`.
- `open`: no sign-in. Everyone shares one built-in account (personal labs only).

### External PostgreSQL

```yaml
postgres:
  mode: external
  external:
    existingSecret: benchtop-db   # key `url` holds the full connection URL
```

### Your own courses only

Serve your team's courses and none of the built-in ones. Build them into an image
derived from Benchtop's, which also validates them at build time:

```dockerfile
FROM heknon/benchtop:<version>
COPY courses/ /app/team-courses/
RUN BENCHTOP_COURSES_DIR=/app/courses:/app/team-courses BENCHTOP_COURSES_DISABLED=builtin \
    python -m benchtop validate
```

```yaml
image: {repository: registry.internal/platform/academy, tag: "1.0.0"}
courses:
  builtIn: false
  extra: {inImage: true}
```

Or mount `engine: static` courses from a volume with
`courses.extra.volume: {persistentVolumeClaim: {claimName: team-courses}}` (see
`ci/team-values.yaml`). To keep some built-in courses, leave `builtIn: true` and list
the others in `courses.disabled`.

## Key values

| Value | Default | Meaning |
|---|---|---|
| `image.repository` / `image.tag` | `heknon/benchtop` / appVersion | One image for the api, runner, controller and scenario services. |
| `courses.builtIn` | `true` | `false` switches off every built-in course and its infrastructure; only your own courses are served. |
| `courses.disabled` | `[]` | Course ids never to serve (`BENCHTOP_COURSES_DISABLED`). A built-in live course listed here also loses its infrastructure. |
| `courses.enabled` | `[]` | An allow-list (`BENCHTOP_COURSES`). Empty serves every course found, minus the disabled ones. |
| `courses.extra.volume` / `courses.extra.inImage` | `{}` / `false` | Your own courses: a volume mounted at `courses.extra.mountPath`, or already in a derived image there. |
| `courses.extra.backends` | `[]` | Shared backends your courses use (e.g. `[victoriametrics]`). |
| `courses.observability.enabled` | `true` | Turns on the shop, the collector and the course's backends. |
| `courses.observability.backends` | `[victoriametrics, jaeger, victorialogs]` | Backends for this course. The UI refers to this exact path. |
| `courses.rabbitmq.enabled` | `true` | Turns on rmq1–3, the pipeline and the controller. |
| `courses.rabbitmq.maxSandboxes` | `6` | Maximum number of learner sandbox pods at once. |
| `courses.s3.enabled` | `true` | Turns on s3store, docshare and the request tap on the api's port 7481. |
| `courses.s3.store.memstoreBytes` | `3221225472` | Object store capacity, held in RAM. A full store needs about 1.8 times this in the pod's memory limit (6 Gi by default). |
| `courses.s3.adminAccessKey` / `adminSecretKey` | `""` | Keys of the gateway's admin user. If empty, they are generated once and kept in a Secret. |
| `courses.kafka.enabled` | `true` | Turns on the Kafka cluster, Connect, the registry, kafka-orders and kafka-controller. |
| `courses.kafka.adminPassword` | `""` | SCRAM password of `User:admin`. If empty, it is generated once and kept in a Secret. |
| `courses.kafka.files.accessModes` | `[ReadWriteMany]` | The volume Connect, the API and kafka-orders share. Use RWX, or `files.persistence: false` on a single-node cluster. |
| `courses.kafka.nodes.podSecurityContext` | `runAsNonRoot` | On clusters other than OpenShift, add `fsGroup: 1000` so the nodes can write their volumes. |
| `courses.redis.enabled` | `true` | Turns on redislab and gigtix. |
| `courses.redis.lab.maxSandboxes` / `perOwner` | `60` / `2` | Redis sandboxes at once, in total and per learner. |
| `courses.redis.lab.maxmemory` | `64mb` | `maxmemory` of each sandbox node. Keep `lab.resources.limits.memory` (4 Gi) above what your sandboxes need. |
| `courses.redis.lab.dataMedium` | `""` | Set `Memory` to keep the sandboxes' data directory in RAM. |
| `courses.redis.gigtix.enabled` / `rate` | `true` / `30` | Deploy gigtix and its requests per second. |
| `rabbitmq.image` | `docker.io/library/rabbitmq:3.13-management` | The image for the rmq nodes. |
| `rabbitmq.imagePrefix` | `""` | Registry prefix for the images the controller starts (sandbox and perf-test). It must end in `/`. If empty, it falls back to `global.imageRegistry`. |
| `rabbitmq.erlangCookie.existingSecret` | `""` | If empty, a random cookie is generated and kept across upgrades. |
| `rabbitmq.memory` | `1Gi` | The memory limit for each node. It also sets the RabbitMQ memory override. |
| `controller.sandbox.storage` | `pvc` | Storage for sandbox nodes: `pvc` or `emptydir`. |
| `api.auth.*`, `api.ldap.*` | see values.yaml | Sign-in settings. |
| `route.enabled` | `true` | Creates an OpenShift Route with edge TLS. |
| `ingress.enabled` | `false` | Creates an Ingress (use this on plain Kubernetes). |
| `backendRoutes.expose` | `[grafana, jaeger]` | Backend UIs to publish as Routes. Lesson links use them. |
| `runner.networkPolicy.enabled` | `true` | Limits runner egress to the api (8000, and 7481 for the S3 tap), the collector, the shop (8080), rmq (5672), the Kafka brokers (9092, 9094), the schema registry (8080), redislab's taps (21000-23999) and DNS. |
| `rabbitmq.networkPolicy.enabled` | `true` | Rules for rmq and sandbox ingress, plus deny-all for pods labelled `benchtop.dev/net=isolated`. |
| `backends.<id>.mode` | `bundled` | Use `bundled` or `external` (with `external.url`). |

All values are checked against `values.schema.json`.

## Plain Kubernetes

On plain Kubernetes:
- Set `route.enabled=false` and `ingress.enabled=true`.
- Set explicit UIDs, because some images otherwise run as root and fail `runAsNonRoot`. See `ci/kubernetes-values.yaml`, which sets the pod security context and also `controller.sandbox.runAsUser/fsGroup` for sandbox pods.

## Validate

```bash
helm lint deploy/helm/benchtop
for f in deploy/helm/benchtop/ci/*.yaml; do helm lint deploy/helm/benchtop -f "$f"; done
helm template bt deploy/helm/benchtop -f deploy/helm/benchtop/ci/ldap-values.yaml
```
