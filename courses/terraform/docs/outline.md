# Course outline: Terraform on OpenShift

## Tracks

| Track id | Title | For whom | Requires |
|---|---|---|---|
| core | Terraform from zero | anyone new to Terraform, or self-taught and unsure of the model | none (generic providers only) |
| state | State, refactoring and teams | people who apply Terraform for a team and must change live infrastructure without breaking it | the cluster, for the `kubernetes` backend and import lessons |
| openshift | Terraform on OpenShift | engineers managing projects, apps, RBAC and Helm releases on OpenShift with Terraform | the cluster |
| design | Judgment | people deciding how a team should structure and run Terraform on OpenShift | the cluster |
| terraform-incidents | Incidents | anyone who has finished the openshift track, or already runs Terraform in production | the cluster and the `kestrel` scenario |

## Lessons

### Module: core/basics: The plan and apply loop

- **Assumes:** a terminal, reading HCL or JSON
- **Skip if:** you have written and applied Terraform configurations before

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| core/first-apply | Plan, read, apply | config | happy | 8 | core-workflow, provider-requirements, saved-plans | nothing | `target/terraform/internal/command/apply.go#ApplyCommand`, `target/terraform/internal/command/jsonplan/plan.go:220` | `main.tf` with `random_pet` and `local_file`, applied from a saved plan | state holds both resources; the file holds the pet name; the console ran `plan -out` before `apply tfplan` |
| core/variables | Variables, expressions and outputs | config | options | 10 | variables-outputs, expressions, dynamic-blocks | Plan, read, apply | `target/terraform/internal/command/arguments/vars.go:25`, `target/terraform/internal/lang/langrefs/references.go` | typed variables, a `for` expression reshaping a team list into a map, outputs | `terraform output -json` equals the expected map; a probe with `-var` overrides tfvars |
| core/dependencies | Order without `depends_on` | config | failure | 8 | dependency-graph | Plan, read, apply | `target/terraform/internal/command/graph.go#GraphCommand` | references instead of a hard-coded name | a probe destroys and re-applies from empty with `-parallelism=10` and succeeds |
| core/providers-and-locks | Provider versions and the lock file | task | failure | 8 | provider-requirements, lock-file | Plan, read, apply | `target/terraform/internal/depsfile/locks.go#Locks`, `target/terraform/internal/command/providers_lock.go#ProvidersLockCommand` | commands and a version constraint | lock file pins 3.9.1 under the new constraint; `init -upgrade` was run; the managed resource is unchanged |

### Module: core/shape: Many of a thing, and rules about them

- **Assumes:** the plan and apply loop
- **Skip if:** you know why `for_each` replaced `count`, and use `create_before_destroy` deliberately

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| core/count-shift | Remove one item, lose two | config | failure | 12 | count-vs-for-each, moved-blocks | Variables, expressions and outputs | `target/terraform/internal/terraform/eval_count.go#evaluateCountExpression`, `target/terraform/internal/configs/moved.go#decodeMovedBlock` | `for_each` plus `moved` blocks | plan has zero deletes except the removed item; files keep their content |
| core/conditions | Fail early: validation and conditions | config | failure | 10 | conditions, check-blocks | Variables, expressions and outputs | `target/terraform/internal/configs/checks.go#CheckRule` | `validation`, `precondition`, `postcondition` | probes: bad inputs fail at plan with the learner's message; good inputs pass |
| core/replace-order | Why replacement order matters | config | failure | 10 | create-before-destroy, forced-replacement | Plan, read, apply | `target/terraform/internal/configs/resource.go:63` | `create_before_destroy` with a unique name | plan replaces with `create` before `delete`; apply succeeds |

### Module: core/modules: Modules and tests

- **Assumes:** the plan and apply loop, variables
- **Skip if:** you write versioned modules with tests

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| core/modules | Extract a module | config | happy | 12 | modules, module-sources, moved-blocks | Variables, expressions and outputs | `target/terraform/internal/configs/module_merge.go`, `target/terraform/internal/addrs/module_package.go` | `modules/team/`, a `for_each` call, `moved` blocks | state addresses under `module.team["..."]`; passwords unchanged; plan clean |
| core/testing | Test a module with `terraform test` | config | options | 12 | terraform-test | Extract a module | `target/terraform/internal/command/test.go#TestCommand`, `target/terraform/internal/configs/mock_provider.go:305` | `tests/team.tftest.hcl` with `mock_provider` | the learner's tests pass on the correct module and fail on three broken versions |

### Module: state/live: Changing live infrastructure

- **Assumes:** the plan and apply loop, OpenShift namespaces
- **Skip if:** you have used `state mv`, `-refresh-only`, `import` and `removed` blocks on purpose

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| state/surgery | Inside the state: `list`, `show`, `mv`, `rm` | task | failure | 12 | state-basics, state-surgery | Plan, read, apply | `target/terraform/internal/states/statefile/file.go:23`, `target/terraform/internal/command/state_mv.go#StateMvCommand`, `target/terraform/internal/command/state_rm.go#StateRmCommand` | state commands that move a resource without touching it | the object survives (same UID); plan shows no changes |
| state/drift | Drift: who changed it? | task | failure | 10 | drift, core-workflow | Plan, read, apply | `target/terraform/internal/command/jsonformat/diff.go` | `plan -refresh-only`, then a decision per change | state accepts one change and the config reverts the other |
| state/lost-state | The state is gone | config | failure | 12 | state-basics, import-blocks | Inside the state | `target/terraform/internal/configs/import.go#decodeImportBlock`, `target/terraform/internal/command/arguments/query.go` | `import` blocks, generated config | every live object is in state; plan shows no creates |
| state/handover | Hand a project over without deleting it | config | failure | 8 | removed-blocks | Inside the state | `target/terraform/internal/configs/removed.go#decodeRemovedBlock` | a `removed` block with `destroy = false` | the namespace still exists; it is gone from state |

### Module: state/team: Terraform for a team

- **Assumes:** what state is
- **Skip if:** you run Terraform from CI with remote state and saved plans

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| state/kubernetes-backend | State in the cluster | config | happy | 10 | remote-state | Inside the state | `target/terraform/internal/backend/remote-state/kubernetes/backend.go:56` | a `backend "kubernetes"` block and `init -migrate-state` | Secret `tfstate-default-<suffix>` holds the resources; no local state left |
| state/locks | A stuck lock | task | failure | 8 | state-locking | State in the cluster | `target/terraform/internal/states/statemgr/locker.go#Locker`, `target/terraform/internal/command/unlock.go#UnlockCommand` | inspect the Lease, `force-unlock <id>` | the Lease is released; an apply succeeds; the console shows the holder was inspected first |
| state/ci-plans | Plans in CI: `-out`, exit codes, `-target` | task | failure | 10 | saved-plans, targeting | Plan, read, apply | `target/terraform/internal/plans/plan.go#Plan`, `target/terraform/internal/command/arguments/plan.go:19`, `target/terraform/internal/command/arguments/extended.go:83` | commands | `-detailed-exitcode` seen with exit 2; stale plan rejected; the targeted apply's leftover drift converged |

### Module: openshift/basics: Projects and apps

- **Assumes:** `oc` basics, Deployments and Services
- **Skip if:** your Terraform already deploys apps that pass SCC admission and are reached through Routes

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| openshift/provider-auth | Connect to the cluster, then a second context | config | failure | 10 | k8s-provider-auth, provider-aliases | Plan, read, apply | `target/terraform-provider-kubernetes/kubernetes/provider.go:97`, `target/terraform-provider-kubernetes/kubernetes/provider.go:104` | provider blocks with `config_path`, `config_context` and an alias | typed resources and `kubernetes_manifest` both apply; each namespace was created by the right ServiceAccount (`managedFields`) |
| openshift/project-annotations | The plan that never goes clean | config | failure | 10 | projects-namespaces, controller-owned-fields | Connect to the cluster | `target/terraform-provider-kubernetes/kubernetes/provider.go:198`, `target/openshift-api/security/v1/consts.go#UIDRangeAnnotation` | `ignore_annotations` for the SCC annotations | two plans after apply show no changes; the UID range annotation is unchanged |
| openshift/deploy-app | Deploy an app behind a Route | config | happy | 12 | routes, rollout-waits | The plan that never goes clean | `target/openshift-api/route/v1/types.go#RouteSpec`, `target/openshift-api/route/v1/types.go:347` | Deployment, Service, Route with edge TLS | HTTPS 200 through the router at the Route host; Route admitted |
| openshift/quota | A project with a quota, and the rollout it blocks | config | failure | 10 | projects-namespaces, quotas-limits | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_resource_quota_v1.go#resourceKubernetesResourceQuotaV1`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_limit_range_v1.go#resourceKubernetesLimitRangeV1` | quota, LimitRange, and requests that fit | Deployment available with 3 replicas inside the quota |
| openshift/scc | The image that wants root | config | failure | 12 | scc-admission, rbac, data-sources | Deploy an app behind a Route | `target/openshift-api/security/v1/types.go#SecurityContextConstraints`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_role_binding_v1.go#resourceKubernetesRoleBindingV1` | either an image that runs as any uid, or a ServiceAccount granted `nonroot-v2` | pods Running; the SCC and uid are consistent with the chosen fix |
| openshift/rollout | Green apply, broken app | config | failure | 10 | rollout-waits, partial-apply | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_deployment_v1.go:214`, `target/terraform/internal/command/apply.go#ApplyCommand` | `wait_for_rollout`, a readiness probe, a timeout | a probe apply of a bad image fails; a good image applies; Deployment available; plan clean |
| openshift/replace-downtime | Update or replace: what users see | experiment | judgment | 12 | create-before-destroy, rollout-waits | Deploy an app behind a Route | `target/terraform/internal/configs/resource.go:63` | answers after watching | availability through the router during two applies |

### Module: openshift/config: Configuration and secrets

- **Assumes:** deploying an app with Terraform
- **Skip if:** your config changes roll pods and your secrets stay out of state

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| openshift/config-rollout | A config change nobody sees | config | failure | 10 | secrets-config | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_config_map_v1_data.go#resourceKubernetesConfigMapV1Data` | a checksum annotation on the pod template | after a ConfigMap change, the app serves the new value |
| openshift/secrets | Sensitive is not secret | config | failure | 12 | secrets-config, sensitive-values | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_secret_v1.go#resourceKubernetesSecretV1`, `target/terraform/internal/configs/named_values.go:39`, `target/terraform/internal/lang/marks/marks.go#Sensitive` | a write-only Secret value from an ephemeral input | the Secret exists in the cluster; the value is nowhere in state or plan JSON |

### Module: openshift/ownership: When the cluster writes too

- **Assumes:** deploying an app with Terraform
- **Skip if:** your plans are clean right after an apply, on every cluster

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| openshift/hpa | Terraform versus the autoscaler | config | failure | 8 | replicas-vs-hpa, ignore-changes | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_horizontal_pod_autoscaler_v2.go#resourceKubernetesHorizontalPodAutoscalerV2`, `target/terraform/internal/configs/resource.go:66` | an HPA and `ignore_changes` on replicas | after the lab scales, plan shows no replica change and still detects an image change |
| openshift/manifest-ownership | `kubernetes_manifest` and field managers | config | failure | 12 | manifest-field-ownership, typed-vs-manifest | Connect to the cluster | `target/terraform-provider-kubernetes/manifest/provider/apply.go:105`, `target/terraform-provider-kubernetes/manifest/provider/import.go:175`, `target/terraform-provider-kubernetes/docs/resources/manifest.md` | `kubernetes_manifest` with `computed_fields` and `field_manager` | apply succeeds after another field manager's edit; plan clean |
| openshift/crd-stages | A CRD and its resources | config | failure | 10 | manifest-plan-time, operators-crds | `kubernetes_manifest` and field managers | `target/terraform-provider-kubernetes/manifest/provider/plan.go`, `target/terraform-provider-kubernetes/docs/resources/manifest.md` | two configurations, applied in order | the CRD exists, the custom resources exist |
| openshift/network-policy | Lock down a project, keep the Route | config | failure | 10 | network-policy | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_network_policy_v1.go#resourceKubernetesNetworkPolicyV1` | default deny plus an allow from the router | HTTP 200 through the router; a pod in another namespace is refused |

### Module: openshift/data: Data and releases

- **Assumes:** deploying an app with Terraform
- **Skip if:** you guard PVCs against replacement and handle failed Helm upgrades

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| openshift/pvc-replace | The change that empties a volume | config | failure | 10 | persistent-data, prevent-destroy | Deploy an app behind a Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_persistent_volume_claim_v1.go#resourceKubernetesPersistentVolumeClaimV1`, `target/terraform/internal/configs/resource.go:64` | `prevent_destroy` and a change that updates in place | the PVC UID is unchanged and the data file is still there |
| openshift/helm | Helm releases and a failed upgrade | config | failure | 12 | helm-release | Connect to the cluster | `target/terraform-provider-helm/helm/resource_helm_release.go:123`, `target/terraform-provider-helm/helm/resource_helm_release.go:624` | `helm_release` with values, `atomic`, `wait`, `timeout` | a probe with a bad value rolls back; release `deployed` at the good revision; app answers through its Route |

### Module: design/structure: Structuring Terraform for OpenShift

- **Assumes:** the openshift track
- **Skip if:** you already maintain Terraform for several teams and clusters

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| design/env-layout | One module, two environments | config | happy | 12 | modules, workspaces | Extract a module and pin it | `target/terraform/internal/configs/module_merge.go`, `target/terraform/internal/command/workspace_select.go#WorkspaceSelectCommand` | `envs/staging` and `envs/prod` calling `modules/app` | `staging-shop` and `prod-shop` exist with each environment's replicas and image |
| design/boundaries | What Terraform should own | quiz | failure | 10 | gitops-boundary, helm-drift, cluster-install, workspaces | One module, two environments | `target/terraform-provider-kubernetes/docs/guides/getting-started.html.md`, `target/openshift-api/config/v1/types_infrastructure.go` | answers | answer key; the provider-configuration failure and the workspace Secret names reproduced in the lab |

### Module: terraform-incidents/kestrel: Incidents on kestrel's platform

- **Assumes:** the openshift track
- **Skip if:** never; these are the capstones

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| terraform-incidents/payments-permission-denied | Payments can't read its files | incident | capstone | 15 | projects-namespaces, controller-owned-fields, scc-admission | The plan that never goes clean | `target/openshift-api/security/v1/consts.go#UIDRangeAnnotation` | answers and an evidence command | live cluster and scenario repo |
| terraform-incidents/capacity-dips | Capacity drops every time CI runs | incident | capstone | 12 | replicas-vs-hpa, drift, gitops-boundary | Terraform versus the autoscaler | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_horizontal_pod_autoscaler_v2.go#resourceKubernetesHorizontalPodAutoscalerV2` | answers and an evidence command | live cluster and scenario repo |
| terraform-incidents/stuck-lock | Nobody can apply | incident | capstone | 10 | state-locking, remote-state | A stuck lock | `target/terraform/internal/backend/remote-state/kubernetes/backend.go:56` | answers and an evidence command | the Lease and the scenario's CI log |
| terraform-incidents/legacy-cleanup | Shop went down during a cleanup PR | incident | capstone | 15 | count-vs-for-each, namespace-destroy | Remove one item, lose two | `target/terraform/internal/terraform/eval_count.go#evaluateCountExpression` | answers and an evidence command | scenario repo history, CI log, namespace creation times |
| terraform-incidents/staging-in-prod | Staging changes showed up in prod | incident | capstone | 12 | workspaces, saved-plans, provider-aliases | One module, two environments | `target/terraform/internal/command/workspace_select.go#WorkspaceSelectCommand` | answers and an evidence command | state Secrets and live objects |
| terraform-incidents/hardening-503 | 503s since the security hardening | incident | capstone | 12 | network-policy, module-sources, modules, routes | Lock down a project, keep the Route | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_network_policy_v1.go#resourceKubernetesNetworkPolicyV1` | answers and an evidence command | live cluster, router responses, repo history |
| terraform-incidents/config-not-live | Yesterday's config change isn't live | incident | capstone | 10 | secrets-config, helm-drift | A config change nobody sees | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_config_map_v1_data.go#resourceKubernetesConfigMapV1Data` | answers and an evidence command | live pods and ConfigMap |

## Capstone incidents

| id | Symptom brief | Hidden fault | Fault | Misleading symptom | Signals | When / where / what | Evidence |
|---|---|---|---|---|---|---|---|
| terraform-incidents/payments-permission-denied | "payments pods crash with Permission denied on /data since this morning. Nobody deployed payments." | a CI apply of an unrelated change rewrote the `payments` namespace's annotations; OpenShift assigned a new UID range; the next pod restart ran as a uid that doesn't own the volume's files | `ci-apply:namespace-labels`, `pod-restart:payments` | the only change merged was a label on a different namespace | namespace annotation `openshift.io/sa.scc.uid-range`; pod `runAsUser`; file owner on the PVC | when: the CI apply; where: `kubernetes_namespace_v1.payments`; what: annotations managed by Terraform, so SCC annotations stripped | `oc get ns payments -o jsonpath='{.metadata.annotations.openshift\.io/sa\.scc\.uid-range}'` differs from `ls -n /data` owner |
| terraform-incidents/capacity-dips | "Every pipeline run, shop's latency spikes for a few minutes. CI only changes docs." | the app team added an HPA with `oc`; every apply resets `replicas` to 2 | `oc-create:hpa-shop`, `ci-apply:docs-only` | the HPA looks broken | Deployment `replicas` history; plan JSON `update` on `spec.0.replicas`; router latency | when: first CI apply after the HPA; where: `kubernetes_deployment_v1.shop` `replicas`; what: Terraform and the HPA both own replicas | `terraform plan` shows `replicas = 6 -> 2` |
| terraform-incidents/stuck-lock | "Terraform says 'Error acquiring the state lock' for everyone since lunch." | a CI job was killed mid-apply; its Lease still holds the lock | `ci-apply-killed` | the error names a user who is on holiday | Lease `lock-tfstate-default-kestrel`; CI log | when: the killed job; where: the Lease in `tf-state`; what: lock not released by a killed process; safe to unlock only after confirming no run is active | `oc get lease -n tf-state -o yaml` shows the holder and acquire time |
| terraform-incidents/legacy-cleanup | "shop was down for four minutes this afternoon. The only merge was 'remove legacy project'." | the projects list used `count`; removing an earlier entry shifted indexes, so the shop and payments namespaces were destroyed, and their replacements failed to create while the old ones terminated; the next CI run recreated everything | `ci-apply:remove-legacy` | the removed project was empty, so the PR looked harmless | plan JSON / CI log with `delete` on `kubernetes_namespace_v1.project[1]`; namespace creation timestamps | when: the CI apply; where: `kubernetes_namespace_v1.project`; what: `count` index shift | namespace `shop` `creationTimestamp` equals the CI apply time; CI log lists the destroy |
| terraform-incidents/staging-in-prod | "prod shop is running the staging image with one replica." | the release job ran with `TF_WORKSPACE=prod` but `-var-file=staging.tfvars` | `ci-apply:wrong-varfile` | the image tag looks like a bad image build | state Secret serials; Deployment image and replicas; `managedFields` time | when: the release job; where: workspace `prod`; what: environment selected by two inputs that disagreed | `oc get secret -n tf-state` serials; Deployment image tag `staging` |
| terraform-incidents/hardening-503 | "shop returns 503 since the security hardening work. Pods are healthy." | a module version bump added a default-deny NetworkPolicy without an allow for the router namespace | `ci-apply:module-bump` | pods Ready and Service endpoints populated | router 503s; NetworkPolicies in `shop`; module version in `modules.json` | when: the module bump apply; where: `module.project_shop`; what: default deny blocks the router | `oc get networkpolicy -n shop` lists `default-deny` and no router allow |
| terraform-incidents/config-not-live | "We changed shop's FEATURE_FLAGS yesterday; the app still serves the old value." | the ConfigMap changed but the pod template didn't, so pods kept the old env | `ci-apply:configmap-only` | the apply reported success | ConfigMap data vs pod env; pod start time | when: the apply; where: `kubernetes_config_map_v1.shop`; what: env from a ConfigMap is read at pod start | pod start time is older than the ConfigMap's `managedFields` time |

## Decisions

- **OpenShift through MicroShift.** The course needs real Route and SCC behaviour; MicroShift 4.20 (OKD) provides both in one container. Lessons that would need Projects, BuildConfigs, ImageStreams or OAuth are deliberate gaps (concept map).
- **Generic providers first.** The core track uses `random`, `local`, `null` and `time` so the language is learned without a cluster, and so it is useful to people who will use Terraform elsewhere. Every other track uses the cluster.
- **Kinds.** `config` (edit `.tf` files, press Run: the lesson's command sequence runs in a persistent workspace), `task` (console commands), `quiz`, `experiment`, `incident`. There are no code lessons in a general-purpose language: Terraform configuration is the code.
- **Incidents are driven by a CI bot.** Faults are real changes committed to the scenario's Terraform repository and applied by a simulated CI job, or real `oc` changes, at a random time. The learner investigates with `terraform`, `oc` and `git`, exactly as on a real platform team.
- **The lab names objects per workspace.** Each workspace gets its own namespaces (`<ws>-...`) and Route hosts (`<route>-<ws>-<project>.apps.lab`, which the router's `*.apps.lab` certificate covers), so lessons that create projects are isolated without per-learner clusters.
- **One experiment** (`replace-downtime`): Terraform's interesting behaviour is in plans and state, which `config` and `task` lessons grade directly.
- **40 lessons, not 62.** The first draft split topics into lessons too thin to stand alone (a separate `count` lesson before `count-shift`, a Route-503 lesson apart from deploying the app, Helm in three pieces, four one-topic quizzes). Merged lessons each make the learner fix something real; low-priority concepts with no failure worth a lesson moved to deliberate gaps.
