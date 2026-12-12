# Architecture

```
            browser
               │  Route / Ingress (TLS)
        ┌──────▼───────┐        ┌──────────┐
        │   benchtop   │───────▶│ postgres │  users, progress, paths, drafts
        │  (api role)  │        └──────────┘
        │  UI + API    │──LDAP──▶ your directory
        └┬────┬────┬───┘
         │    │    │ per-course engines
   runner│    │    └──────────────┐
  ┌──────▼─┐  │ otel engine       │ rabbitmq engine
  │ runner │  │                   │
  └──┬──┬──┘  ▼                   ▼
     │  │  collector ─▶ VM, Jaeger, VictoriaLogs, Elastic     controller ─▶ rmq1..3, sandboxes
     │  └──────────────▶ shop (5 services)                      │ Docker or Kubernetes API
     └────────────────────────────────────────────────────▶ rmq 5672, pipeline (5 services)
```

One image runs every role, chosen by its first argument:

| Role | Port | What it does |
|---|---|---|
| `api` (default) | 8000 (and 7481) | the site: React UI, API, sign-in, catalog, paths, every course engine, the OTLP tap (`/tap/`), the RabbitMQ ledger (`/ledger/`) and, on 7481, the S3 request tap |
| `runner` | 8001 | runs learner code with CPU, memory and time limits; holds no credentials |
| `controller` | 8002 | operates the RabbitMQ nodes: stop, kill, pause, partition, rabbitmqctl, PerfTest, sandbox clusters |
| `terraform-runner` | 8003 | runs learners' terraform and oc commands in their workspace directories, with that workspace's kubeconfig only |
| `validate` | | checks every course and exits 1 on errors (run during the image build) |

The scenario services (the shop, the order pipeline and docshare) run from the same
image too: `courses/<id>/scenarios/<id>/app.py`. The S3 course's object store,
`s3store`, is the upstream Ceph image running `courses/s3/deploy/store/ceph-lab.sh`: one
monitor, one RAM-backed OSD and the object gateway (RGW) on 7480.

## Courses, engines and the catalog

`server/benchtop/catalog.py` loads `courses/*/course.yaml`. Each live course gets:

- a **Registry** of its lesson packs, backend plugins and scenarios (`plugins.py`)
- a **CourseRuntime** with what every course shares: quizzes, query lessons,
  verifications, the shared scenario and its faults, drills (`course_runtime.py`)
- an **Engine** for what only its technology needs (`engines/`):
  - `otel`: runs code with an OTLP endpoint, collects the run's telemetry through the
    tap, and grades spans, metrics and logs. It also runs Collector-config lessons.
  - `rabbitmq`: gives each run and workspace its own vhost, records what the broker
    saw (the ledger plus management API snapshots), runs console commands through the
    controller, and creates sandbox clusters.
  - `terraform`: gives each learner a workspace (files plus OpenShift projects
    `<ws>-*` and a ServiceAccount), runs setup, run, command and check as jobs that
    stream over SSE, and grades what Terraform planned, what it recorded in state and
    what the cluster holds. It runs the kestrel incident platform and its read-only
    investigation console. Its routes live under `/api/courses/terraform/`.
  - `s3`: gives each run an RGW user and buckets of its own (`run-<id>-<name>`), seeded
    from the lesson, and sends the run's boto3 traffic through the **request tap**, a
    small proxy in the api process (port 7481) that attributes every request to its run
    or scenario service by access key, can inject 503 SlowDown, and exports
    `s3tap_*` metrics plus `s3_bucket_*` gauges for docshare's buckets. It grades what
    the store holds, what the program sent and what other identities may do, and runs
    the incidents' read-only console as docshare's auditor.
  - `static`: reading, quizzes, queries and verifications only. Planned courses use
    no engine.

Lesson ids are `<pack>/<slug>` everywhere (URLs, progress, drafts), so pack ids are
unique across the whole site. `validate` enforces this, and also checks the ids that
planned courses' outlines will use.

Per-course API routes live under `/api/courses/<course>/...` (scenario, activity,
proxy, cluster, paths). Lesson and run routes find the course from the lesson id.

## The RabbitMQ controller

The controller is the only component allowed to change infrastructure. It has two
drivers behind one HTTP API (`engines/rabbitmq/controller*.py`):

| | Docker (compose) | Kubernetes (OpenShift) |
|---|---|---|
| shared nodes | containers labelled `rabbitmq-lab.node=rmqN` | single-replica StatefulSets labelled `benchtop.dev/node=rmqN` |
| stop / start | stop / start the container | scale to 0 / 1 |
| kill | kill the container | scale to 0, delete the pod with no grace period |
| pause | docker pause | SIGSTOP the Erlang processes through exec (`benchtop.dev/paused` annotation) |
| disconnect | detach from the network | label `benchtop.dev/net=isolated`; a deny-all NetworkPolicy matches it |
| sandboxes | containers on a private network | bare Pods behind a headless Service, owned by the controller Deployment |

The Kubernetes driver needs only a namespaced Role (pods, exec, logs, statefulsets/scale,
services, configmaps, PVCs). It runs with an arbitrary UID and no privileges.

## The web app

`web/` is a React + Vite app. `SiteProvider` loads the catalog (`/api/meta`). Inside
a course, `CourseProvider` loads that course's detail and engine metadata, so the same
pages (course, path, lesson, lab) work for every engine. Engine-specific parts live
in `web/src/engines/<engine>/` (workbench, inspector, scenario drawer, lab page).
Progress is stored per user on the server, with a local copy for instant updates.
