# Benchtop

Hands-on courses on real infrastructure, on one site. Every exercise runs against
the real system (a real OpenTelemetry Collector and backends, a real three-node
RabbitMQ cluster, real Terraform against a real OpenShift cluster, a real Ceph
object gateway, a real three-broker Kafka cluster, real Redis servers, Sentinels
and clusters) and is graded on what that system actually did.

| Course | Status | Lessons | Hours | Recommended paths |
|---|---|---|---|---|
| OpenTelemetry & Observability | live | 80 | 11.5 | instrumenting a service, SRE on call, platform/Collector, Elastic teams, incident fast track, full course |
| RabbitMQ | live | 84 | 13.5 | app developer (new), app developer (experienced), cluster operator, incident fast track, full course |
| Terraform on OpenShift | live | 40 | 7.5 | new to Terraform, developer deploying to OpenShift, platform engineer, incident fast track, full course |
| S3 & Object Storage | live | 57 | 8.0 | application developer, data engineer, security and access reviewer, architect, incident fast track, full course |
| Apache Kafka (for application developers) | live | 106 | 15.0 | app developer (new), app developer (experienced), stream processing, data and integration, incident fast track, full course |
| Redis | live | 67 | 10.0 | application developer (new to Redis), experienced developer, architect, incident fast track, full course |
| Kubernetes & OpenShift | planned | – | – | outline published |

Each course offers **recommended paths** for different roles. A path lists its
steps, outcomes and prerequisites, and says how many hours it takes. Hours are
computed from the lessons it contains, so they stay true as lessons change. Learners
follow a path, and the course outline, Next/Previous and their progress then follow it.

## Run it

**Your own machine** (Docker or Podman):

```sh
./benchtop up            # build and start everything: http://localhost:8000
./benchtop use jaeger    # optional: more OpenTelemetry backends (victorialogs, elastic)
./benchtop validate      # check every course's content and paths.yaml
```

The Terraform course runs a single-node OpenShift (MicroShift) in a privileged
container; `./benchtop up` starts it first and prepares it (a few minutes the first
time). Where privileged containers aren't allowed, set `BENCHTOP_TERRAFORM_CLUSTER=off`
in `.env`: the course still loads, without a cluster for its exercises.

**OpenShift, for a team**: `helm install benchtop deploy/helm/benchtop`. See
[docs/openshift.md](docs/openshift.md) and the chart's README.

People sign in with **LDAP** (or Active Directory) when it is configured, and with
local Benchtop accounts otherwise. See [docs/auth.md](docs/auth.md).

## Repository

```
courses/<id>/          one folder per course
  course.yaml          title, engine, status, backends, scenario defaults
  paths.yaml           recommended paths (declarative, checked on load)
  lessons/<pack>/      lesson packs: pack.yaml + one folder per lesson
  backends/<id>/       backend plugins (plugin.yaml, adapter.py)
  scenarios/<id>/      the shared system lessons break (plugin.yaml, app.py)
  deploy/              config the course's infrastructure needs
  docs/                the course's design artifacts (concept map, outline, ...)
server/benchtop/       the API, auth, catalog and course engines (otel, rabbitmq, terraform, s3, kafka, redis, static)
web/                   the React site
deploy/helm/benchtop   the Helm chart (OpenShift)
skills/                the interactive-course-builder skill that builds new courses
```

- [docs/architecture.md](docs/architecture.md): how the pieces fit together
- [docs/paths.md](docs/paths.md): the `paths.yaml` format
- [docs/adding-a-course.md](docs/adding-a-course.md): adding a course, and running Benchtop with only your own courses
- [docs/auth.md](docs/auth.md): sign-in, LDAP and user state
- [docs/openshift.md](docs/openshift.md): deploying for a team

## Develop

```sh
cd server && pip install -r requirements.txt && python -m pytest -q tests
cd web && bun install && bun run dev      # proxies /api to localhost:8000
```

Benchtop brings together Signal Lab and RabbitMQ Lab. Both are now courses here.
