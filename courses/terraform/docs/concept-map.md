# Concept map: Terraform on OpenShift

## Subject

- **Target:** Terraform 1.17.3 (`target/terraform`, the `v1.17.3` tag) driving OpenShift 4.20
  through the `hashicorp/kubernetes` 3.6.0 (`target/terraform-provider-kubernetes`) and
  `hashicorp/helm` 3.3.0 (`target/terraform-provider-helm`) providers. The cluster is MicroShift
  4.20 built from OKD (`target/microshift-assets`); OpenShift API types are in
  `target/openshift-api`. Generic providers (`random`, `null`, `local`, `time`, `tls`) carry the
  language and state lessons that need no cluster.
- **Audience:** platform and application engineers who run workloads on OpenShift and are asked to
  manage projects, apps, RBAC and Helm releases with Terraform. They know `oc` or `kubectl` basics
  and YAML; they may have used Terraform a little or not at all. The course takes them to the point
  where they can refactor live state safely, run Terraform for a team, and diagnose a bad apply.
- **Evidence used:** Terraform's `CHANGELOG.md` and source (`internal/configs`, `internal/command`,
  `internal/states`, `internal/refactoring`, the `kubernetes` backend); the kubernetes provider's
  `CHANGELOG.md` (perpetual-diff and metadata fixes), its docs (`docs/index.md` on
  `ignore_annotations`, `docs/resources/manifest.md` "Before you use this resource") and guides;
  the helm provider's resource schema; OpenShift's `route/v1` and `security/v1` types; and the
  phase-0 spike, which reproduced on the live cluster: `kubernetes_manifest` failing with
  "no client config" when only `KUBECONFIG` is set, a Route returning 503 because `targetPort`
  named the Service port, and an unrelated apply stripping a namespace's SCC annotations so
  OpenShift assigned it a new UID range (`1000140000/10000` became `1000150000/10000`).

## Inventory

| Component | Kind | Artifacts |
|---|---|---|
| Terraform CLI: init, plan, apply, destroy | CLI | `target/terraform/internal/command/init.go#InitCommand`, `target/terraform/internal/command/plan.go#PlanCommand`, `target/terraform/internal/command/apply.go#ApplyCommand` |
| Configuration language: resources, lifecycle, moved/import/removed, checks | library | `target/terraform/internal/configs/resource.go:63`, `target/terraform/internal/configs/moved.go#decodeMovedBlock`, `target/terraform/internal/configs/import.go#decodeImportBlock`, `target/terraform/internal/configs/removed.go#decodeRemovedBlock`, `target/terraform/internal/configs/checks.go#CheckRule` |
| Expansion: count and for_each | library | `target/terraform/internal/terraform/eval_count.go#evaluateCountExpression`, `target/terraform/internal/terraform/eval_for_each.go` |
| State: file format, lineage, serial, locking | library | `target/terraform/internal/states/statefile/file.go:23`, `target/terraform/internal/states/statemgr/lineage.go#NewLineage`, `target/terraform/internal/states/statemgr/locker.go#Locker` |
| State commands | CLI | `target/terraform/internal/command/state_mv.go#StateMvCommand`, `target/terraform/internal/command/state_rm.go#StateRmCommand`, `target/terraform/internal/command/state_list.go#StateListCommand`, `target/terraform/internal/command/unlock.go#UnlockCommand` |
| `kubernetes` state backend (Secret + Lease) | library | `target/terraform/internal/backend/remote-state/kubernetes/backend.go:56`, `target/terraform/internal/backend/remote-state/kubernetes/backend.go#KubernetesLeaseClient` |
| Plan files and JSON output | file format | `target/terraform/internal/plans/plan.go#Plan`, `target/terraform/internal/command/jsonplan/plan.go:220` |
| Dependency lock file | file format | `target/terraform/internal/depsfile/locks.go#Locks`, `target/terraform/internal/command/providers_lock.go#ProvidersLockCommand` |
| `terraform test` and mock providers | CLI | `target/terraform/internal/command/test.go#TestCommand`, `target/terraform/internal/configs/mock_provider.go:305` |
| kubernetes provider: typed resources | provider | `target/terraform-provider-kubernetes/kubernetes/provider.go:198`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_namespace_v1.go#resourceKubernetesNamespaceV1`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_deployment_v1.go:214` |
| kubernetes provider: `kubernetes_manifest` (server-side apply) | provider | `target/terraform-provider-kubernetes/manifest/provider/apply.go:105`, `target/terraform-provider-kubernetes/manifest/provider/import.go:175`, `target/terraform-provider-kubernetes/docs/resources/manifest.md` |
| helm provider: `helm_release` | provider | `target/terraform-provider-helm/helm/resource_helm_release.go:123` |
| OpenShift Route API and router | API + controller | `target/openshift-api/route/v1/types.go#RouteSpec`, `target/openshift-api/route/v1/types.go:347` |
| OpenShift SCC admission | API + admission plugin | `target/openshift-api/security/v1/types.go#SecurityContextConstraints`, `target/openshift-api/security/v1/consts.go#UIDRangeAnnotation` |
| MicroShift node services | cluster | `target/microshift-assets/manifests.d/000-microshift-kindnet/04-daemonset.yaml`, `target/microshift-assets/manifests.d/001-microshift-topolvm/02-topolvm.yaml` |

## Concepts

Scores are 1–5. Priority = frequency + blast + confusion.

| id | Concept | Freq | Blast | Confusion | Priority | Artifacts | Confusion evidence |
|---|---|---|---|---|---|---|---|
| core-workflow | init, plan, apply, destroy: what each reads and writes | 5 | 3 | 2 | 10 | `target/terraform/internal/command/plan.go#PlanCommand`, `target/terraform/internal/command/apply.go#ApplyCommand` | none local; the basic loop |
| provider-requirements | `required_providers`, version constraints, where providers come from | 4 | 3 | 3 | 10 | `target/terraform/internal/command/init.go#InitCommand`, `target/terraform/internal/configs/state_store.go` | 1.17.0 changelog: "variables and locals in provider requirements" is new, so older patterns differ |
| lock-file | `.terraform.lock.hcl`, `init -upgrade`, hashes for other platforms | 3 | 3 | 3 | 9 | `target/terraform/internal/depsfile/locks.go#Locks`, `target/terraform/internal/command/providers_lock.go#ProvidersLockCommand` | `providers lock` exists because `init` records only the local platform's hashes |
| variables-outputs | typed input variables, tfvars and precedence, outputs | 5 | 2 | 2 | 9 | `target/terraform/internal/command/arguments/vars.go:25`, `target/terraform/internal/command/output.go#OutputCommand` | none local |
| expressions | locals, `for` expressions, conditionals, built-in functions | 5 | 1 | 2 | 8 | `target/terraform/internal/lang/langrefs/references.go` | 1.17.0: `pow` and `log` panicked on non-numbers |
| dependency-graph | implicit references, `depends_on`, the graph, cycles | 4 | 3 | 3 | 10 | `target/terraform/internal/command/graph.go#GraphCommand`, `target/terraform/internal/dag/mermaid.go` | 1.17.2: "Providers referencing a managed resource with destroy=false can cause a cycle" |
| count-vs-for-each | `count` keys by position, `for_each` by key; removing an item from a list re-indexes and destroys | 4 | 5 | 4 | 13 | `target/terraform/internal/terraform/eval_count.go#evaluateCountExpression`, `target/terraform/internal/terraform/eval_for_each.go` | the `moved` block docs exist largely to migrate `count` to `for_each`; reproduced in the lab |
| dynamic-blocks | `dynamic` blocks for repeated nested blocks (container env, ports) | 3 | 1 | 3 | 7 | `target/terraform/internal/lang/langrefs/references.go` | none local beyond docs |
| data-sources | reading existing objects: `kubernetes_*` data sources, `kubernetes_resource` | 4 | 2 | 2 | 8 | `target/terraform-provider-kubernetes/docs/data-sources/resource.md` | provider docs: data sources ignore `ignore_annotations` |
| state-basics | state maps addresses to real objects; lineage and serial | 4 | 4 | 3 | 11 | `target/terraform/internal/states/statefile/file.go:23`, `target/terraform/internal/states/statemgr/lineage.go#NewLineage` | lineage mismatch errors when pushing state from another history |
| drift | refresh, `-refresh-only`, drift made by people and by controllers | 4 | 4 | 3 | 11 | `target/terraform/internal/command/jsonformat/diff.go` | spike: `oc scale` drift shown, a Route annotation added with `oc` not shown |
| state-surgery | `state list/show/mv/rm`, `pull/push`, when each is right | 2 | 5 | 3 | 10 | `target/terraform/internal/command/state_mv.go#StateMvCommand`, `target/terraform/internal/command/state_rm.go#StateRmCommand` | `state rm` forgets, never deletes: a common belief is the reverse |
| moved-blocks | `moved` blocks to rename and restructure without destroying | 3 | 4 | 3 | 10 | `target/terraform/internal/configs/moved.go#decodeMovedBlock`, `target/terraform/internal/refactoring/move_statement.go` | provider CHANGELOG 3.x: `moved` from deprecated unversioned types needs Terraform 1.8+ |
| import-blocks | `import` blocks and `-generate-config-out` for objects made with `oc` | 3 | 3 | 3 | 9 | `target/terraform/internal/configs/import.go#decodeImportBlock`, `target/terraform/internal/command/arguments/query.go` | provider CHANGELOG: "Import by resource identity is new and requires Terraform 1.12" |
| removed-blocks | `removed` blocks: stop managing without deleting | 2 | 4 | 3 | 9 | `target/terraform/internal/configs/removed.go#decodeRemovedBlock` | newer than `state rm`, still unfamiliar |
| create-before-destroy | `create_before_destroy` and why replacement order matters for names | 3 | 4 | 3 | 10 | `target/terraform/internal/configs/resource.go:63` | fails with fixed `metadata.name`: the new object collides with the old |
| prevent-destroy | `prevent_destroy` as a guard on namespaces and PVCs | 2 | 5 | 2 | 9 | `target/terraform/internal/configs/resource.go:64` | it does not stop removing the block from config |
| ignore-changes | `ignore_changes` for fields others own | 4 | 3 | 3 | 10 | `target/terraform/internal/configs/resource.go:66` | provider docs: template annotations need `ignore_changes`, not `ignore_annotations` |
| forced-replacement | `-replace`, `replace_triggered_by`, `taint` | 2 | 3 | 2 | 7 | `target/terraform/internal/configs/resource.go:219`, `target/terraform/internal/command/taint.go#TaintCommand` | none local |
| conditions | variable `validation`, `precondition`, `postcondition` | 3 | 3 | 2 | 8 | `target/terraform/internal/configs/checks.go#CheckRule` | none local |
| check-blocks | `check` blocks: warnings that never block an apply | 2 | 2 | 3 | 7 | `target/terraform/internal/configs/checks.go#decodeCheckBlock` | they warn, they don't fail: often mistaken for preconditions |
| sensitive-values | `sensitive` hides output, not state; ephemeral values and write-only arguments | 3 | 4 | 4 | 11 | `target/terraform/internal/lang/marks/marks.go#Sensitive`, `target/terraform/internal/configs/named_values.go:39` | 1.17.0: ephemeral diagnostics were "previously lost"; Secret data sits in plain JSON in state |
| modules | module inputs, outputs, composition | 4 | 3 | 2 | 9 | `target/terraform/internal/configs/module_merge.go` | none local |
| module-sources | registry, git and local sources; version pinning | 3 | 3 | 3 | 9 | `target/terraform/internal/addrs/module_package.go` | an unpinned git source changes under you on `init -upgrade` |
| provider-aliases | aliased providers, passing them to modules, two clusters in one config | 2 | 3 | 4 | 9 | `target/terraform-provider-kubernetes/kubernetes/provider.go:104` | `configuration_aliases` and `providers = {}` are rarely understood first time |
| workspaces | CLI workspaces, and why they are a weak boundary between environments | 3 | 4 | 4 | 11 | `target/terraform/internal/command/workspace_select.go#WorkspaceSelectCommand` | the backend names Secrets `tfstate-{workspace}-{suffix}`: one cluster, one credential for every env |
| remote-state | the `kubernetes` backend, `init -migrate-state` | 3 | 4 | 3 | 10 | `target/terraform/internal/backend/remote-state/kubernetes/backend.go:56` | backend docs: large states are chunked into several Secrets |
| state-locking | locks, a stuck lock, `force-unlock` | 2 | 4 | 3 | 9 | `target/terraform/internal/states/statemgr/locker.go#Locker`, `target/terraform/internal/command/unlock.go#UnlockCommand` | the `kubernetes` backend locks with a Lease that outlives a killed run |
| remote-state-data | `terraform_remote_state` and the coupling it creates | 2 | 3 | 3 | 8 | `target/terraform/internal/builtin/providers/terraform/provider.go:35` | reading another config's whole state needs read access to all of it |
| saved-plans | `plan -out`, applying a saved plan, plan JSON, `-detailed-exitcode` for CI | 3 | 4 | 3 | 10 | `target/terraform/internal/plans/plan.go#Plan`, `target/terraform/internal/command/arguments/plan.go:19` | exit code 2 means "changes", not "error" |
| targeting | `-target` and why it is an emergency tool | 2 | 4 | 3 | 9 | `target/terraform/internal/command/arguments/extended.go:83` | Terraform prints a warning on every targeted apply |
| terraform-test | `.tftest.hcl` run blocks, assertions, `mock_provider`, `override_resource` | 2 | 2 | 3 | 7 | `target/terraform/internal/command/test.go#TestCommand`, `target/terraform/internal/configs/mock_provider.go:305` | 1.17.0 changelog: test cleanup ordering fixed |
| fmt-validate | `fmt`, `validate` | 4 | 1 | 1 | 6 | `target/terraform/internal/command/fmt.go#FmtCommand`, `target/terraform/internal/command/validate.go#ValidateCommand` | none |
| provisioners | `local-exec`, `terraform_data`, why provisioners are a last resort | 2 | 3 | 3 | 8 | `target/terraform/internal/builtin/provisioners/local-exec/resource_provisioner.go`, `target/terraform/internal/builtin/providers/terraform/provider.go:38` | a provisioner failure taints the resource |
| partial-apply | a failed apply leaves state partly updated; re-running converges | 2 | 4 | 3 | 9 | `target/terraform/internal/command/apply.go#ApplyCommand` | provider CHANGELOG: "Missing Resource Identity After Update" with `wait_for_rollout` |
| k8s-provider-auth | provider configuration: kubeconfig, context, token; `KUBECONFIG` vs `KUBE_CONFIG_PATH` | 4 | 3 | 4 | 11 | `target/terraform-provider-kubernetes/kubernetes/provider.go:97`, `target/terraform-provider-kubernetes/manifest/provider/provider_config.go` | spike: `kubernetes_manifest` failed "cannot create REST client: no client config" with only `KUBECONFIG` set |
| typed-vs-manifest | typed `*_v1` resources vs `kubernetes_manifest`: what each tracks | 4 | 2 | 4 | 10 | `target/terraform-provider-kubernetes/docs/resources/manifest.md`, `target/terraform-provider-kubernetes/docs/guides/versioned-resources.md` | docs recommend `kubernetes_manifest` only for CRDs and types the provider lacks |
| manifest-plan-time | `kubernetes_manifest` needs the API and the CRD at plan time | 3 | 3 | 4 | 10 | `target/terraform-provider-kubernetes/manifest/provider/plan.go`, `target/terraform-provider-kubernetes/docs/resources/manifest.md` | docs: "requires API access during planning time ... cannot be created in the same apply" |
| manifest-field-ownership | server-side apply, `field_manager`, `computed_fields`, fields Terraform never sees | 3 | 3 | 4 | 10 | `target/terraform-provider-kubernetes/manifest/provider/apply.go:105`, `target/terraform-provider-kubernetes/manifest/provider/import.go:175` | spike: an annotation added with `oc` produced no diff |
| projects-namespaces | an OpenShift project is a namespace plus annotations the cluster writes | 4 | 4 | 4 | 12 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_namespace_v1.go#resourceKubernetesNamespaceV1`, `target/openshift-api/security/v1/consts.go#UIDRangeAnnotation` | spike: an unrelated apply removed `openshift.io/sa.scc.uid-range` and the project got a new range |
| controller-owned-fields | perpetual diffs from metadata the cluster writes; `ignore_annotations`, `ignore_labels`, `kubernetes_annotations` | 4 | 4 | 4 | 12 | `target/terraform-provider-kubernetes/kubernetes/provider.go:198`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_annotations.go#resourceKubernetesAnnotations` | provider docs index: "Terraform will remove them since they are not presented in the code"; CHANGELOG perpetual-diff fixes (GH-2380) |
| scc-admission | SCC admission: `restricted-v2`, UIDs from the namespace range, images that assume root | 4 | 4 | 4 | 12 | `target/openshift-api/security/v1/types.go#SecurityContextConstraints`, `target/openshift-api/security/v1/types.go#RunAsUserStrategyOptions` | spike: pods got `openshift.io/scc: restricted-v2` and uid 1000140000 without asking |
| routes | Routes: host, path, TLS termination, `targetPort` | 4 | 3 | 4 | 11 | `target/openshift-api/route/v1/types.go#RouteSpec`, `target/openshift-api/route/v1/types.go:347`, `target/openshift-api/route/v1/types.go#TLSConfig` | spike: `targetPort = 80` (the Service port) gave 503 from the router |
| rollout-waits | `wait_for_rollout`, timeouts, an apply that fails after the object changed | 4 | 3 | 3 | 10 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_deployment_v1.go:214` | CHANGELOG GH-2789: provider "not waiting for rollout" on DaemonSets |
| replicas-vs-hpa | Terraform resetting replicas an autoscaler or a person set | 3 | 4 | 3 | 10 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_horizontal_pod_autoscaler_v2.go#resourceKubernetesHorizontalPodAutoscalerV2` | spike: `oc scale --replicas=5` planned back to 2 |
| secrets-config | Secrets and ConfigMaps from Terraform: state exposure, and config changes that don't roll pods | 4 | 4 | 3 | 11 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_secret_v1.go#resourceKubernetesSecretV1`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_config_map_v1_data.go#resourceKubernetesConfigMapV1Data` | a ConfigMap change leaves running pods on the old value |
| rbac | ServiceAccounts, Roles, RoleBindings; granting an SCC with `use` | 3 | 4 | 3 | 10 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_role_binding_v1.go#resourceKubernetesRoleBindingV1`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_service_account_v1.go#resourceKubernetesServiceAccountV1` | provider CHANGELOG 3.x: `api_group = ""` shows a one-time update |
| quotas-limits | ResourceQuota and LimitRange: pods rejected at admission, not at plan | 3 | 3 | 3 | 9 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_resource_quota_v1.go#resourceKubernetesResourceQuotaV1`, `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_limit_range_v1.go#resourceKubernetesLimitRangeV1` | plan succeeds; the ReplicaSet reports `FailedCreate` |
| network-policy | NetworkPolicy: default deny, and the router's namespace | 2 | 4 | 3 | 9 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_network_policy_v1.go#resourceKubernetesNetworkPolicyV1` | allowing traffic from the router needs the ingress namespace label |
| persistent-data | PVCs, and what destroying or replacing them deletes | 3 | 5 | 3 | 11 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_persistent_volume_claim_v1.go#resourceKubernetesPersistentVolumeClaimV1` | a replaced PVC is a new, empty volume |
| namespace-destroy | destroying a namespace resource deletes everything in it, managed or not | 2 | 5 | 3 | 10 | `target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_namespace_v1.go:37` | the namespace holds objects Terraform never created |
| helm-release | `helm_release`: values, `set_sensitive`, `atomic`, `wait`, failed upgrades | 4 | 3 | 3 | 10 | `target/terraform-provider-helm/helm/resource_helm_release.go:123`, `target/terraform-provider-helm/helm/resource_helm_release.go:624` | a failed upgrade without `atomic` leaves the release `failed` |
| helm-drift | objects a chart created, edited outside Helm, are invisible to Terraform | 2 | 3 | 4 | 9 | `target/terraform-provider-helm/helm/resource_helm_release.go#values` | Terraform compares release values, not the live objects |
| operators-crds | installing a CRD or operator and its custom resources: two stages | 3 | 3 | 4 | 10 | `target/terraform-provider-kubernetes/manifest/provider/plan.go`, `target/terraform-provider-kubernetes/docs/resources/manifest.md` | same "plan time" warning as manifest-plan-time |
| gitops-boundary | what Terraform should own on OpenShift and what belongs to GitOps or the app team | 3 | 3 | 3 | 9 | `target/terraform-provider-kubernetes/docs/guides/getting-started.html.md` | judgment; two tools owning one field fight forever |
| cluster-install | installing OpenShift clusters (installer, ROSA `rhcs` provider), and why the cluster and its workloads belong in separate states | 2 | 5 | 3 | 10 | `target/openshift-api/config/v1/types_infrastructure.go` | needs a cloud account |
| openshift-only-apis | ProjectRequest templates, BuildConfigs, ImageStreams, DeploymentConfigs | 2 | 2 | 3 | 7 | `target/openshift-api/project/v1/types.go`, `target/openshift-api/build/v1/types.go`, `target/openshift-api/image/v1/types.go` | MicroShift does not serve them |
| oauth-identity | OAuth and identity providers | 1 | 4 | 3 | 8 | `target/openshift-api/config/v1/types_oauth.go` | MicroShift has no OAuth server |
| hcp-terraform | HCP Terraform and Enterprise: remote runs, policy sets | 2 | 3 | 2 | 7 | `target/terraform/internal/cloud/backend.go` | needs a HashiCorp account |
| stacks | Terraform Stacks | 1 | 2 | 3 | 6 | `target/terraform/internal/stacks/stackruntime/internal/stackeval/for_each.go` | HCP-only workflow |
| provider-development | writing a provider | 1 | 2 | 3 | 6 | `target/terraform-provider-kubernetes/main.go` | a different job |

## Failure modes

| Concept | What breaks | Symptom | Signal that shows it |
|---|---|---|---|
| core-workflow | apply without reviewing the plan; plan reviewed against a different state than applied | changes nobody expected | plan JSON `resource_changes[].change.actions`; `cmd:terraform show -json` |
| provider-requirements | no version constraint; `init -upgrade` takes a new major | plan suddenly shows changes on every resource | `.terraform.lock.hcl` diff; `cmd:terraform providers` |
| lock-file | lock file not committed, or only one platform's hashes | CI `init` fails "the current package ... doesn't match any of the checksums" | `cmd:terraform init` exit code and message |
| dependency-graph | missing dependency (`kubernetes_manifest` referencing by string), or a cycle | Route created before its Service; "Cycle:" error | `cmd:terraform graph`; apply order in output |
| count-vs-for-each | an element removed from a `count` list | plan destroys and recreates every later project | plan JSON: `delete` + `create` on `[1]`, `[2]`...; namespaces Terminating |
| state-basics | state lost or two copies diverge | Terraform tries to create what exists ("already exists") | `cmd:terraform state list`; API `409 AlreadyExists` |
| drift | someone `oc edit`s a managed field; a controller writes metadata | plan wants to revert changes; apply undoes a hotfix | plan JSON `update` on fields not in the commit |
| state-surgery | `state rm` then re-apply; `state mv` to a wrong address | duplicate objects, or objects destroyed on next apply | `cmd:terraform state list`, plan JSON |
| moved-blocks | rename without `moved` | destroy and create of the same object | plan JSON `previous_address` absent, `delete`+`create` |
| import-blocks | imported config differs from live object | first apply changes or replaces the imported object | plan JSON after import |
| removed-blocks | block deleted instead of `removed { lifecycle { destroy = false } }` | object deleted | plan JSON `delete` |
| create-before-destroy | CBD with a fixed `metadata.name` | apply fails "already exists" midway | apply error; `cmd:terraform state list` |
| prevent-destroy | guard missing on the PVC or namespace | data gone after a refactor | plan JSON `delete` on `kubernetes_persistent_volume_claim_v1` |
| ignore-changes | ignoring too much hides real drift; too little fights a controller | replicas flip every apply, or config changes never applied | plan JSON |
| forced-replacement | `-replace` on a stateful object | data loss | plan JSON `["delete","create"]` |
| conditions | no validation on inputs | a bad value reaches the cluster and fails late | `cmd:terraform plan` error text |
| sensitive-values | Secret data or tokens in state; `nonsensitive()` in an output | credentials readable by anyone with state access | the state Secret `tfstate-default-*` contents |
| modules | module output not exposed, inputs too loose | duplicated config, copy-paste drift | `cmd:terraform validate` |
| module-sources | unpinned source | behaviour changes without a code change | `.terraform/modules/modules.json` |
| provider-aliases | resources sent to the wrong cluster or namespace | a "staging" change appears in prod | provider config in plan; `cmd:oc get -A` |
| workspaces | apply in the wrong workspace | prod changed by a staging pipeline | `cmd:terraform workspace show`; state Secret serial |
| remote-state | migration done twice or skipped | two states for one environment | Secrets `tfstate-*` in the state namespace |
| state-locking | killed run leaves the Lease | "Error acquiring the state lock" for everyone | the Lease `lock-tfstate-*`; `cmd:terraform force-unlock` |
| remote-state-data | consumer reads an output that was renamed | downstream plan fails or gets null | `cmd:terraform output` |
| saved-plans | applying a stale saved plan | "Saved plan is stale" | `cmd:terraform apply tfplan` exit code |
| targeting | `-target` leaves dependents unapplied | config and cluster disagree until a full plan | full plan after the targeted apply |
| provisioners | provisioner fails | resource tainted, replaced next apply | state `status: tainted` |
| partial-apply | rollout timeout after the Deployment changed | apply errors, state already updated; rerun "succeeds" with no change | state serial; Deployment `ProgressDeadlineExceeded` |
| k8s-provider-auth | wrong context or credentials | apply hits the wrong cluster, or "no client config" | provider error text; `cmd:oc whoami --show-context` |
| manifest-plan-time | CRD and its CR in one config | plan fails: no matches for kind | `cmd:terraform plan` error text |
| manifest-field-ownership | conflicting field managers | apply fails with a conflict, or another tool's edits invisible | server-side apply `managedFields` |
| projects-namespaces | namespace annotations managed by Terraform, so the SCC annotations are stripped | project gets a new UID range; restarted pods can no longer read their volumes | namespace annotation `openshift.io/sa.scc.uid-range`; pod `runAsUser`; `Permission denied` in pod logs |
| controller-owned-fields | metadata written by the cluster not ignored | perpetual diff on every plan | plan JSON: same `update` after every apply |
| scc-admission | an image that needs root, or a fixed `run_as_user` outside the range | pods never start | ReplicaSet event `FailedCreate ... unable to validate against any security context constraint` |
| routes | `targetPort` names the Service port, or TLS misconfigured | router answers 503 | HTTP 503 from the router; Route `status.ingress` |
| rollout-waits | `wait_for_rollout = false` hides a broken image | apply green, app down | Deployment `status.unavailableReplicas`; pod `ImagePullBackOff` |
| replicas-vs-hpa | Terraform owns `replicas` with an HPA present | capacity drops on every apply | Deployment replicas history; plan JSON |
| secrets-config | ConfigMap changed, pods not restarted | new config not live | pod env vs ConfigMap data |
| rbac | binding to the wrong subject, or missing `use` on an SCC | pods rejected, or too much access | `cmd:oc auth can-i`; SCC admission event |
| quotas-limits | quota smaller than requested resources | apply waits, then rollout times out | ReplicaSet event `exceeded quota` |
| network-policy | default deny without allowing the router | Route returns 503 | HTTP 503; NetworkPolicy list |
| persistent-data | PVC replaced by a change to a ForceNew field | app comes back empty | plan JSON replace on the PVC; new PV name |
| namespace-destroy | namespace removed from config | every object in it deleted, managed or not | plan JSON `delete` on `kubernetes_namespace_v1`; namespace `Terminating` |
| helm-release | upgrade fails without `atomic` | release `failed`, next apply errors | `cmd:helm history`; `helm_release` status |
| helm-drift | chart objects edited out of band | Terraform reports no changes while the live object differs | `cmd:helm get manifest` vs live object |
| operators-crds | CR planned before its CRD exists | first plan fails | plan error |
| gitops-boundary | Terraform and Argo CD both own a field | value flips back and forth | `managedFields`; Deployment generation churn |
| hcp-terraform | a run in HCP Terraform applies with workspace variables nobody reviewed | unexpected changes from a remote run | n/a: deliberate gap |
| cluster-install | cluster lost through Terraform state | unrecoverable without backups | n/a: deliberate gap |
| oauth-identity | identity provider misconfigured | logins fail | n/a: deliberate gap |

## Observable surface

| Source | How to read it | Latency | Attribution |
|---|---|---|---|
| Plan | `terraform plan -out` then `terraform show -json`: `resource_changes` (actions, `previous_address`, `importing`, replace paths), `output_changes`, diagnostics | 1–10 s | the workspace directory |
| State | `terraform show -json` (local) or the `kubernetes` backend Secret `tfstate-<workspace>-<suffix>`: resources, attributes, serial, lineage | immediate | the workspace directory or Secret suffix |
| Live cluster objects | the Kubernetes API with the lab's own credentials: namespaces and annotations, Deployments and their status, pods (`runAsUser`, `openshift.io/scc`), Routes and `status.ingress`, Secrets, RBAC, PVCs, Leases, events | under 1 s | namespaces labelled `tf-lab/workspace=<id>`; names prefixed with the workspace id |
| HTTP through the OpenShift router | the lab requests `http://<node>/` with the Route's host header | under 1 s after the Route is admitted | the Route host `<name>-<workspace>.apps.lab` |
| Command output and exit codes | the runner streams each command's stdout, stderr and exit code | immediate | one stream per run |
| Console history | every command a learner ran in the workspace, with exit code | immediate | the workspace |
| `terraform test` results | `terraform test -json` | 5–30 s | the workspace |
| Files | the workspace files after a run (`.terraform.lock.hcl`, generated config) | immediate | the workspace |
| Cluster audit trail for incidents | Kubernetes events and `managedFields` timestamps; the scenario repo's git log; state serials in the backend | immediate | the scenario namespaces |

## Deliberate gaps

| Concept | Reason |
|---|---|
| openshift-only-apis | MicroShift does not serve ProjectRequests, BuildConfigs, ImageStreams or DeploymentConfigs, so nothing could be graded against a real API; DeploymentConfigs are deprecated in OpenShift 4.14+ anyway. |
| oauth-identity | MicroShift has no OAuth server or identity providers. |
| hcp-terraform | Needs a HashiCorp account and network access; the course teaches the same workflow (remote state, locks, saved plans, CI exit codes) with the CLI. |
| stacks | HCP-only workflow, rare among OpenShift users. |
| provider-development | A different job from using Terraform. |
| fmt-validate | Used in every lesson's workflow, not taught on its own; priority 6. |
| provisioners | Priority 8. Mentioned in `core/dependencies` (why `terraform_data` with `local-exec` is a last resort) but not a lesson: on OpenShift the job is done by Jobs, operators or Helm hooks. |
| remote-state-data | Priority 8. `terraform_remote_state` couples configurations to each other's whole state; `design/env-layout` passes values through module inputs instead and says why. |
