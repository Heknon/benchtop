# Platform: Terraform on OpenShift (MicroShift 4.20, OKD)

## Decision

The lab is a fork of the RabbitMQ Lab platform: the FastAPI server, the React
UI, the plugin loader, accounts, progress and the drills engine. The server
package is `tf_lab` and its settings are `TF_LAB_*`. The RabbitMQ Lab grades a
program's run against a broker. This lab grades what Terraform **planned**, what
it **recorded** in state and what the **cluster** holds, so the run and capture
layers were rebuilt:

- **Workspaces, not runs.** Each learner owns a working directory
  (`/workspaces/<ws>`) and a set of namespaces (`<ws>-*`). Setting a lesson up
  wipes both, copies the starter files and runs the lesson's setup steps
  (`workspaces.py`). Files, state and the cluster persist between commands, as
  they would on a real laptop.
- **One runner for every command.** The editor's Run button, the console and the
  grader all execute `bash -lc` in the workspace through the runner
  (`runner.py`), with the workspace's environment (`KUBECONFIG` for its own
  ServiceAccount, `TF_CLI_CONFIG_FILE` pointing at the offline provider mirror).
- **A grader that reads Terraform and the cluster** (`grader.py`). Each check
  pass collects observations lazily and caches them: a fresh
  `terraform plan -detailed-exitcode` saved as JSON, `terraform show -json` of
  the state, outputs, objects read with `oc` as cluster admin, HTTP through the
  OpenShift router, `terraform test` runs of hidden variants, and the console
  history.
- **Cluster access is narrow** (`cluster.py`, `deploy/cluster/bootstrap.yaml`).
  The lab holds the admin kubeconfig; learners get a token for
  `tf-lab-workspaces/ws-<ws>`, which a ValidatingAdmissionPolicy confines to
  namespaces named `<ws>-*` and to CRDs whose name contains the workspace id.

- **The kestrel scenario runs outside the workspaces** (`scenario.py`). Its
  repository and CI checkout live in `TF_LAB_SCENARIO_DIR` (a volume only the
  lab container mounts), because the CI bot applies with the admin kubeconfig
  and the runner can read all of `/workspaces`. Faults are commits by named
  people followed by a CI run (`plugins/scenarios/kestrel/faults.yaml`), or
  `oc` changes (an HPA, a pod restart, a killed apply). The lab requests both
  kestrel Routes every second for the incident chart. Reset restores the
  baseline commit and applies it to both workspaces, recreating namespaces a
  fault changed beyond repair (about 5 to 60 s).
- **The investigation console is read-only by construction.** Each line is
  tokenized and every token re-quoted, so the shell sees no `;`, `$(...)` or
  globs; only `|` between commands. The first word must be one of git,
  terraform, oc, kubectl and a few text tools, with read-only subcommands;
  absolute paths, `..` and identity flags (`--kubeconfig`, `--token`, `git -c`)
  are refused. It runs as `tf-lab-system/investigator`, which can read the
  cluster and take state locks (so `terraform plan` behaves as for a person),
  and nothing else.

The skill's query workbench does not apply: there is no query language in this
subject. Inspecting state and the cluster takes its place (the workbench's
"State and cluster" tab).

## Start

```bash
./lab up                      # builds the image, starts MicroShift, prepares it, starts lab + runner
open http://localhost:8000    # the course
./lab oc get projects         # oc as cluster admin, for authors
./lab test                    # every lesson: starter fails, solution passes
```

The first start takes 3–5 minutes while MicroShift boots.
`deploy/microshift/prepare.sh` runs inside the cluster container on every
`./lab up` and is idempotent. It does the following:

- puts the kubelet and CRI-O on cgroupfs;
- adds `microshift` to the API certificate's names;
- replaces TopoLVM with 40 static `lab-local` volumes;
- tags the app image locally;
- trusts `LAB_EXTRA_CA` if given.

Behind a TLS-intercepting proxy, run `LAB_EXTRA_CA=/path/ca.pem ./lab up`. If
Docker Hub rate-limits you, add `LAB_REGISTRY=mirror.gcr.io/`.

For development without containers, run the server from `server/` with
`python -m tf_lab api` and the `TF_LAB_*` paths pointed at a local terraform,
`oc`, a provider mirror and a kubeconfig. `TF_LAB_RELOAD=true` hot-reloads
lessons.

## Content

| Folder | Holds |
|---|---|
| `lessons/core/` | Terraform itself on local providers: the loop, variables, dependencies, locks, `for_each` and `moved`, conditions, replacement, modules, `terraform test` |
| `lessons/state/` | state surgery, drift, lost state and import, `removed`, the kubernetes backend, locks, plans in CI |
| `lessons/openshift/` | the kubernetes and helm providers on OpenShift: auth, project annotations, apps and Routes, quotas, SCCs, rollouts, config, secrets, HPAs, `kubernetes_manifest`, CRDs, network policy, volumes, Helm |
| `lessons/design/` | environment layout and what Terraform should own |
| `lessons/terraform-incidents/` | 7 capstone incidents on the kestrel scenario |
| `plugins/scenarios/kestrel/` | the kestrel platform repo and the faults incidents inject |
| `deploy/cluster/bootstrap.yaml` | workspace ServiceAccounts, their ClusterRole and the admission policy |
| `deploy/terraform/providers.tf` | every provider a lesson may use, pinned and mirrored into the image |
| `deploy/microshift/` | the cluster's drop-in config and `prepare.sh` |

## Lesson kinds

| Kind | Workbench | Graded by |
|---|---|---|
| config | file tree + HCL editor + terminal; Run applies (or the lesson's `run`) | plan, state, outputs, k8s, http, probe and test checks |
| task | the same workbench; the learner works in the console | the same checks plus `console` (what was typed, in which order) |
| quiz | options, free text, `time`, `outcome`, `live` (a value read from the workspace), `evidence` | answers |
| experiment | the workbench plus a timeline that changes the cluster under the learner | checks and questions |
| incident | the kestrel repo in the workbench, a read-only investigator console, a fault at a random time | evidence, diagnosis and the fix's checks |

## Check types

| Type | Reads | Defined in |
|---|---|---|
| plan | a fresh saved plan as JSON: `no_changes`, actions per address, `replace_order`, `importing`, moved-from, error regex | `server/tf_lab/grader.py` |
| state | `terraform show -json` of state; `absent` for removed addresses | `grader.py` |
| outputs | root outputs: `equals`, `keys`, `present` | `grader.py` |
| k8s | any object by kind, namespace, name or selector: field values, counts, events, `same_uid` (not recreated) | `grader.py`, `cluster.py` |
| http | an HTTP(S) request through the router to a Route host, verified against the ingress CA | `cluster.py` |
| probe | a command in a scratch copy of the workspace: exit code and output regex | `grader.py` |
| test | `terraform test` against hidden variant files (catches hard-coded solutions) | `grader.py` |
| files, console, exit, output | the workspace's files, its console history, and the last command | `grader.py` |

The reference for authors is [`adapter.md`](adapter.md).

## Runner isolation

| Control | Setting |
|---|---|
| User | uid 10001 (`lab`), `no-new-privileges`, all capabilities dropped |
| Filesystem | read-only root, `/tmp` tmpfs; writable only `/workspaces` (shared with the lab) |
| Limits | 2 CPU, 2 GiB, 512 PIDs per container. Per command: RLIMIT_CPU, own process group killed on timeout (`TF_LAB_RUN_TIMEOUT`, 180 s), output capped at 4000 lines |
| Network | the compose network only: the MicroShift API and router. No published ports, no Docker socket, no registry access needed (providers come from `/opt/tf-mirror`) |
| Cluster | the workspace's ServiceAccount token: verbs get/list/watch/create/update/patch/delete on any resource, no bind/escalate/impersonate; SCC `use` only on `nonroot-v2`; writes only in `<ws>-*` namespaces and to CRDs named for the workspace |

Known limitations, also listed for team mode:

- Reads are cluster-wide. A learner can list other learners' namespaces and
  read their Secrets. In open mode there is one learner, so this doesn't
  matter. In accounts mode, treat workspaces as visible to every learner, and
  don't put real credentials in them.
- The workspace directory is shared between lab and runner. A learner's
  command can read anything in its own workspace, including the lab-written
  kubeconfig. That is intended: it is the learner's credential.
- The admin kubeconfig is in a volume that only the lab mounts, never the runner.

## Multi-user and deployment

| Requirement | How this course meets it |
|---|---|
| Per-user isolation | each learner gets one workspace: a directory under `/workspaces`, a ServiceAccount and a kubeconfig, with namespaces named `<ws>-*` (`server/benchtop/engines/terraform/workspaces.py`); setting up a lesson deletes the workspace's namespaces first, so one lesson's leftovers never reach the next. Reads are cluster-wide (see Runner isolation); treat workspaces as visible to every learner |
| Shared scenario | one `kestrel` platform (`scenarios/kestrel`), applied with the admin kubeconfig from a repository only the api mounts (`server/benchtop/engines/terraform/scenario.py`); faults are commits from `faults.yaml` that expire after `BENCHTOP_FAULT_TTL` (900 s) or at the drill's end; `reset()` restores the baseline repository and applies it; `BENCHTOP_SCENARIO_CONTROL=admins` restricts injecting |
| Controller | none of its own: workspace and scenario changes go through `cluster.py` with the admin kubeconfig, which the api mounts and the runner never does; in Compose that is MicroShift's kubeconfig, on OpenShift a ServiceAccount bound to `courses.terraform.clusterRole` (`deploy/helm/benchtop/templates/terraform.yaml`) |
| Arbitrary UID | the image's `/workspaces` and `/var/lib/benchtop` are group 0 and group-writable (`Dockerfile`); providers come from `/opt/tf-mirror`, readable by any UID; the chart sets no `runAsUser` |
| Routes | learner apps get Routes `<route>-<namespace>.<apps domain>` (`BENCHTOP_TERRAFORM_APPS_DOMAIN`, else read from the cluster's ingress config); probes go through `BENCHTOP_TERRAFORM_ROUTER_URL` |
| NetworkPolicies | only the api may call the terraform-runner; it may reach the Kubernetes API (443, 6443), the routers in `openshift-ingress` (80, 443), pods in workspace projects and DNS, and nothing else in the release namespace (`deploy/helm/benchtop/templates/terraform.yaml`); NetworkPolicy lessons check enforcement with a canary and fall back to checking the objects where the CNI does not enforce |
| Auth | open, local accounts or LDAP from the platform (`server/benchtop/auth.py`, `ldap_auth.py`); covered by `server/tests/test_auth.py` and `test_ldap.py` |
| Recovery | if MicroShift is left unhealthy, `./benchtop down` then `./benchtop up` re-prepares the cluster; a failed scenario reset reports which namespaces it could not restore, and deleting `kestrel-*` namespaces then resetting rebuilds them |

## Smoke lesson

`core/first-apply` goes through every layer of the platform:

- the workbench's editor and console;
- the runner (`terraform init` from the mirror, then `plan -out`);
- each check type family:
  - `state`;
  - `probe` (pet.txt matches the output);
  - `console` (the saved plan was applied, after it was made);
  - `plan` (`no_changes`).

`openshift/deploy-app` adds the cluster path:

- the workspace token creates a namespace, Deployment, Service and Route;
- `k8s` checks read them back;
- an `http` check fetches the page through the router over TLS.

`scripts/verify_lessons.py` runs both. Each starter fails at least one check,
and each solution passes them all. This run used the built image, with the
runner in its own read-only container, against MicroShift 4.20:

```text
== core/first-apply        starter: 4/4 checks fail -> PASS   solution: 4/4 pass -> PASS
== openshift/deploy-app    starter: 2/4 checks fail -> PASS   solution: 4/4 pass -> PASS
```

`server/tests/` holds the platform tests (`pytest server/tests`): the runner's
HTTP contract, workspace confinement and timeouts.
