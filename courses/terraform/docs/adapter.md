# Subject adapter: Terraform on OpenShift

How learners work with Terraform and the cluster, what checks read, and which faults the lab
injects. The platform is the Signal Lab / RabbitMQ Lab platform with the broker adapter replaced by
the pieces below.

## Learner outputs

| Lesson kind | Learner submits | Language / format | Entry point | Merged with |
|---|---|---|---|---|
| config | the files of a Terraform root module (any number of `.tf`, `.tfvars`, `.tftest.hcl`, module folders), edited in a file tree | HCL, Terraform 1.17.3 | the workspace directory; Run executes the lesson's `run` commands (default `terraform init -input=false && terraform apply -auto-approve -input=false`) | the workspace as the lesson's `setup` left it: earlier state, objects already in the cluster, files the starter does not show |
| task | shell commands, one per line or typed into the console | bash in the runner: `terraform`, `oc`, `kubectl`, `helm`, `git`, `jq`, coreutils | `commands.sh` (solution) or the console | the workspace and cluster as `setup` left them |
| quiz | answers | options, text, numbers | none: graded from the answer key, or from live values the lab reads (`live` questions) | nothing |
| experiment | answers after watching | options | none: the drills engine runs the timeline (lab-owned workspace applies) and samples availability through the router | the experiment's own namespaces |
| incident | answers, a time and an evidence command | options, time, a shell command | none: the incident engine applies faults to the `kestrel` scenario | the shared scenario |

## Execution

| Kind | Command | Environment | Sandbox and limits | Timeout |
|---|---|---|---|---|
| config, task | `bash -lc '<command>'` in `/workspaces/<ws>` on the runner, one command at a time, output streamed | `TF_CLI_CONFIG_FILE=/etc/tf-lab/terraformrc` (unpacked filesystem mirror, providers symlinked; no plugin cache), `TF_IN_AUTOMATION=1`, `TF_INPUT=0`, `KUBECONFIG` and `KUBE_CONFIG_PATH` = the workspace's kubeconfig (ServiceAccount `ws-<ws>` token), `WS=<ws>`, `APPS_DOMAIN=apps.lab`, `TF_VAR_ws=<ws>`, `HOME=/workspaces/<ws>/.home` | runner container: uid 10001, read-only root, `/workspaces` volume and `/tmp` writable, `cap_drop: ALL`, `no-new-privileges`, 2 GiB, 2 CPU, 512 PIDs; per command RLIMIT_NPROC 256; network: the cluster API and router only | 120 s per command (lesson `runtime.timeout` up to 300 s) |
| grading | the lab asks the runner for observations: `terraform plan -lock=false -input=false -out=.lab/grade.tfplan` + `terraform show -json`, `terraform show -json` (state), `terraform output -json`, `terraform test -json`, probes in a scratch copy of the workspace | same as the workspace, plus lesson `grade.vars` | same runner limits | 180 s |
| cluster reads | the lab reads objects with its own ServiceAccount `tf-lab` (cluster-reader plus Leases) | none | read-only | 10 s |
| router | the lab sends `GET http(s)://<node>/<path>` with `Host: <route host>` | none | none | 5 s |
| experiment, incident | drills timeline: lab-owned workspaces run `terraform apply` as the CI bot; `oc` changes are made with the `tf-lab-chaos` ServiceAccount | shared | one activity at a time; reset at the end, on abort, on stop, and on lab restart | lesson `duration_s` |

## Observable state

| Source | Read by | Latency | Attribution |
|---|---|---|---|
| Plan JSON: `resource_changes[]` with `address`, `type`, `change.actions`, `previous_address`, `change.importing`, `action_reason`, `replace_paths`; `output_changes`; diagnostics | runner, on demand after a run or on Check | 2–20 s | the workspace directory |
| State JSON: `values.root_module` (recursively), resources with attributes; `serial`, `lineage` from the raw state | runner (`terraform show -json`, `terraform state pull`) | 1–5 s | the workspace directory, or the backend Secret named in the lesson |
| Outputs | runner (`terraform output -json`) | 1 s | the workspace |
| Live objects: any kind, by name or label; `metadata.uid`, annotations, `managedFields`, `status`; pods' `openshift.io/scc` annotation and `securityContext` | Kubernetes API as `tf-lab` | under 1 s | namespaces `<ws>-*`, label `tf-lab/workspace=<ws>` added by the lab's admission defaults |
| UIDs recorded at setup | the lab records `metadata.uid` of objects the lesson lists in `setup.remember` | immediate | workspace |
| HTTP through the router | the lab, `Host: <route>-<namespace>.apps.lab` (OpenShift's default host), TLS verified against the ingress CA | under 1 s after Route admission | the host |
| Command output and exit code | runner stream | immediate | one stream per command |
| Console history | the lab stores every command, exit code and a 4 KB output tail per workspace | immediate | workspace |
| `terraform test` results | runner (`terraform test -json`), once per module variant | 5–30 s | workspace + variant |
| Files | runner (`cat` of named paths, JSON parsed when `.json`) | immediate | workspace |
| Scenario evidence for incidents | the scenario repo (`git log`), the CI log (`ci/runs/*.log`), state Secrets and Leases in `tf-state`, events and `managedFields` in `kestrel-*` | immediate | the scenario |
| Availability samples | the lab requests each `kestrel` Route every second during incidents and experiments | 1 s | activity id |

## Check types

| Type | Parameters | Passes when | Failure message example |
|---|---|---|---|
| plan | `where: {address (glob), type, actions, previous_address, importing}`, `count`, `no_changes`, `max: {create, update, delete, replace}`, `vars` | the grading plan satisfies every condition | "The plan destroys `local_file.team[1]` and `local_file.team[2]`; it should destroy only `team[\"ops\"]`. Is something still keyed by position?" |
| state | `where: {address, type, values: {path: value}}`, `count`, `absent`, `backend_secret` | resources in state match | "No `kubernetes_namespace_v1` in state. State holds: `kubernetes_config_map_v1.settings`." |
| k8s | `kind`, `api_version`, `namespace`, `name`, `selector`, `expect: {jsonpath: value \| {regex, gt, lt, in, absent}}`, `count`, `absent`, `same_uid` | the live objects match | "Deployment `web` has 0 of 3 replicas available. Latest event: `FailedCreate ... exceeded quota: compute`." |
| http | `host`, `path`, `scheme`, `status`, `contains` | the router returns that | "The router answered 503 for `web.ab12.apps.lab`: it found the Route but no ready endpoint on port 80." |
| outputs | `equals: {name: value}`, `keys` | `terraform output -json` matches | "`teams` has keys `dev`, `ops`; expected also `sre`." |
| probe | `run` (command in a scratch copy of the workspace), `exit` (0 / nonzero / N), `output` / `output_regex`, `not_output_regex`, `then` (cleanup command) | the command behaves as expected | "`terraform plan -var replicas=0` succeeded; it should be rejected by your validation." |
| console | `regex`, `count`, `succeeded`, `before`, `output_regex` | commands the learner ran match | "You ran `force-unlock` before looking at who held the lock." |
| files | `path`, `regex`, `json: {path: value}`, `absent` | the file in the workspace matches | "`.terraform.lock.hcl` has hashes for `linux_amd64` only; `darwin_arm64` is missing." |
| test | `variants: [{dir, expect: pass\|fail}]` | `terraform test` on each module variant passes or fails as listed | "Your tests pass against `broken/no-validation`, a module that accepts an empty team name. Add a run that expects that input to fail." |
| exit, output | as in the platform | the last Run exited 0 / printed it | "`terraform apply` exited 1: Error creating namespace ... denied request." |
| quiz, live, outcome, time | platform question kinds; `live` compares the answer to a value read from the workspace (plan, state or cluster) | answer key or live value | "This workspace's state has serial 7, not 4." |
| command (incident evidence) | `expect_regex` on the command's output, `must_match` on the command text, `healthy_fails: true` | the command, run read-only in the investigation workspace, prints evidence of the fault | "That command runs, but its output doesn't show the namespace's current UID range." |

`{ws}` in any string parameter expands to the workspace id; `{apps}` to the apps domain, `apps.lab`; so a Route host is `web-{ws}-shop.{apps}`.

## Scenario

- **kestrel's platform.** A Terraform repository at `plugins/scenarios/kestrel/repo/` (copied into a git
  repo at start, with a realistic history) manages four projects: `kestrel-shop` (web app,
  Route, HPA-free Deployment with 2 replicas, ConfigMap), `kestrel-payments` (app with a PVC holding
  files written at bootstrap), `kestrel-legacy` (empty, slated for removal) and `kestrel-staging-shop`,
  through modules `modules/project` and `modules/app`. State is in the `kubernetes` backend
  (`tf-state` namespace, workspaces `default` (prod) and `staging`).
- **CI bot.** The lab runs `terraform plan -out` + `apply` as `ci-bot`, writing `ci/runs/<n>.log`
  into the repo and committing it, exactly as a pipeline would.
- **Traffic.** The lab requests every kestrel Route once a second and records status and latency; the
  incident drawer charts it.
- **Investigation workspace.** Learners get a console in a checkout of the repo with a
  ServiceAccount that can read everything in `kestrel-*` and `tf-state`, plan (Leases allowed), and not
  apply.
- **Reset.** `scenario reset`: delete `kestrel-*` namespaces and state Secrets, restore the repo to the
  baseline commit, `init` and apply baseline for both workspaces, seed payments' data. About 60 s.

## Fault catalogue

| Fault | Parameters | Injected by | Removed by | Time limit | Evidence |
|---|---|---|---|---|---|
| `ci-apply:namespace-labels` | none | CI bot commits `patches/namespace-labels.patch` (labels on `kestrel-shop`; the module manages `metadata.annotations` from a map, so every namespace's SCC annotations are cleared) and applies | scenario reset | incident length | `openshift.io/sa.scc.uid-range` changes on `kestrel-payments`; CI log shows `~ annotations` |
| `pod-restart:payments` | `after_s` | the chaos SA deletes payments' pod | scenario reset | incident length | pod `runAsUser` outside old range; `Permission denied` in logs |
| `oc-create:hpa-shop` | min/max | chaos SA creates an HPA for `kestrel-shop/web` with field manager `kubectl-client-side-apply`, user `dana` | scenario reset | incident length | HPA exists; not in repo |
| `ci-apply:docs-only` | `every_s` | CI bot commits a README change and applies, repeatedly | scenario reset | incident length | CI logs show `~ replicas`; Deployment replicas drop to 2 |
| `ci-apply-killed` | `kill_after_s` | CI bot starts an apply and SIGKILLs it after the Lease is taken | scenario reset (deletes the Lease) | incident length | Lease `lock-tfstate-default-kestrel` with stale holder; CI log ends mid-apply |
| `ci-apply:remove-legacy` | none | CI bot commits removal of `legacy` from the `count`-indexed projects list and applies | scenario reset | incident length | CI log: destroy/create of `project[1..]`; `kestrel-shop` `creationTimestamp` |
| `ci-apply:wrong-varfile` | none | release job applies workspace `default` with `-var-file=staging.tfvars` | scenario reset | incident length | Deployment image `:staging`, replicas 1; prod state serial bumped |
| `ci-apply:module-bump` | none | CI bot bumps `modules/project` ref to `v1.3.0` (adds default-deny NetworkPolicy) and applies | scenario reset | incident length | NetworkPolicy `default-deny` in `kestrel-shop`; router 503 |
| `ci-apply:configmap-only` | none | CI bot changes `FEATURE_FLAGS` in the shop ConfigMap and applies; pods not restarted | scenario reset | incident length | ConfigMap `managedFields` time newer than pod start |
| lesson setup changes | per lesson | `setup.lab` steps run as `tf-lab-chaos` (scale, annotate, edit, create a Lease) | workspace reset | lesson faults expire after 900 s | per lesson |

Every incident timeline starts healthy, applies its faults at a random time, and ends with a reset.

## Isolation

- **Per workspace:** files and state in `/workspaces/<ws>`; a ServiceAccount `ws-<ws>` in
  `tf-lab-workspaces` whose token is the workspace kubeconfig. Its ClusterRole lists verbs
  explicitly (no bind, escalate, impersonate) and grants SCC `use` on `nonroot-v2` only. A ValidatingAdmissionPolicy (`tf-lab-workspace-prefix`)
  rejects any create, update or delete by `ws-<ws>` outside namespaces named `<ws>-*`, and any
  cluster-scoped object whose name does not contain `<ws>` (the only cluster-scoped kind it may write is a CRD, so a lesson's CRD is
  `<plural>.<ws>.lab.example`). Route hosts are `<route>-<namespace>.apps.lab`: a wildcard certificate covers one label, so per-workspace subdomains would fail TLS. Reset deletes `<ws>-*` namespaces
  and the workspace directory.
- **Reads are shared.** RBAC cannot deny reads by namespace name, so a workspace can read other
  workspaces' objects. On one person's machine that is irrelevant; in team mode the lab says so on
  the stack page, and the state of every workspace is local to the runner volume, not in the
  cluster (except in `state/kubernetes-backend` and `state/locks`, which use the workspace's own
  namespace).
- **Shared on purpose:** the `kestrel` scenario and the cluster. Incidents and experiments take the
  single scenario lock.

## Spike

Command:

```text
oc apply -f tf-lab-system.yaml        # namespace, ServiceAccount ws-ab12, ClusterRole, ValidatingAdmissionPolicy + binding
oc create token ws-ab12 -n tf-lab-system --duration=24h   # -> ws-kubeconfig
terraform apply -var kubeconfig=ws-kubeconfig -var ns=ab12-shop
terraform apply -var kubeconfig=ws-kubeconfig -var ns=shop-of-someone-else
oc get cm settings -n ab12-shop -o jsonpath='{.metadata.managedFields[0].manager}'
```

Output:

```text
Apply complete! Resources: 2 added, 0 changed, 0 destroyed.
Error: Error creating namespace
'tf-lab-workspace-prefix' with binding 'tf-lab-workspace-prefix' denied
request: workspace ab12 may only change namespaces named ab12-*, not
ab12-shop   Active   1s
Error from server (NotFound): namespaces "shop-of-someone-else" not found
HashiCorp
```

Earlier spike runs (phase 0, same cluster) also showed: a Route with `targetPort: 80` naming the
Service port answered 503 and `8080` reached the pod; `oc scale --replicas=5` appeared in the next
plan as `replicas = "5" -> "2"`; an annotation added with `oc` on a `kubernetes_manifest` Route did
not appear; and an in-place update of a `kubernetes_namespace_v1` without SCC annotations in config
changed `openshift.io/sa.scc.uid-range` from `1000140000/10000` to `1000150000/10000`.

Consequences for phase 4: the lab installs the policy and the `tf-lab` reader at start; lessons
that create cluster-scoped objects name them with `{ws}`; the field manager `HashiCorp` versus
`kubectl-*` is what incidents use to tell Terraform's changes from people's.

### After the spike

The platform build changed four things the spike had used:

- Workspace ServiceAccounts moved from `tf-lab-system` to their own namespace,
  `tf-lab-workspaces`, bound through its group. The spike's `*/*/*` ClusterRole
  became an explicit verb list.
- Route hosts are OpenShift's default `<route>-<namespace>.apps.lab`. The
  router's certificate is `*.apps.lab`, and a wildcard covers one label.
- OpenShift writes SCC annotations on every namespace, so a second plan is never
  clean without `ignore_annotations`. `openshift/project-annotations` therefore
  moved to right after `openshift/provider-auth`, and later starters include
  the provider block it teaches.
- TopoLVM needs an LVM volume group. It is replaced by 40 static `lab-local`
  hostPath volumes (`deploy/microshift/prepare.sh`).
