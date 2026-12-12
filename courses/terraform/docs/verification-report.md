# Verification report: Terraform Lab

## Run

- **Date:** 2026-12-12
- **Commit:** `5824257` (lessons, platform and scenario), plus the UI fixes committed with this report
- **Components enabled:** MicroShift 4.20 (OKD, Kubernetes 1.33) in a privileged container; the lab
  API with the in-process runner (development mode) and the kestrel scenario; Terraform 1.17.3,
  `oc` 4.20, providers from the offline mirror (kubernetes 3.6.0, helm 3.3.0, random 3.9.1 and
  3.7.2, null, local, time, tls). The lab image (`terraform-lab:local`) was also run on its own
  for the air-gap test.
- **Machine:** 4 vCPU, 15 GiB RAM, Linux 6.18 (cloud sandbox). NetworkPolicy is not enforced by
  this sandbox's CNI (its kernel lacks the nftables features kube-network-policies needs).

## Summary

| Suite | Command | Result |
|---|---|---|
| Static | `lint_artifacts.py course/*.md`; `lint_lessons.py --adapter course/adapter.md <pack>` for each pack; `check_sources.py --repo . course/*.md plugins/lessons/*/*`; `coverage.py course/concept-map.md course/outline.md --lessons plugins/lessons` (all in `scripts/course_tools/`) | PASS (5 artifacts plus the UI review, 40 lessons, every source reference resolves, 53/61 concepts taught with 8 deliberate gaps) |
| Lessons | `python scripts/verify_lessons.py --base http://localhost:8010` | 31/31 solutions pass, 31/31 starters fail |
| Mistakes | `python scripts/verify_lessons.py --mistakes --skip-starter --account <name> <lessons>` | 86/86 mistakes fail with a message that names them, 31/31 alternatives pass |
| Quiz facts | `scripts/incident_suite.py` (answer checks on the live system) and lesson checks | 22/23 multiple-choice facts confirmed live; 1 was wrong and is fixed (stuck-lock, below) |
| Incidents | `cd server && python ../scripts/incident_suite.py` (`./lab incidents` in compose) | 7/7 evidence passes during the fault, 7/7 fails when healthy, 7/7 start times within tolerance |
| Experiments | the drill engine through the API (`POST /api/lessons/openshift/replace-downtime/start`) | 1/1 ran to the end: hypothesis rejected (availability fell to 0.33 in a 10 s window); only the "rejected" answer grades correct |
| Platform tests | `python -m pytest -q server/tests` | 50 passed |
| Packaging | `docker build --no-cache --build-arg REGISTRY=mirror.gcr.io/ --secret id=ca_bundle,src=<ca> .` | PASS: `docker build --no-cache` succeeds; the image holds an unpacked mirror (7 providers, 0 zips) and its terraformrc has no plugin cache |
| Air gap | lab image on an `--internal` Docker network that holds only the MicroShift container; `verify_lessons.py` inside it | PASS (5/5 lessons; the registry host doesn't resolve from inside) |
| Offline scripts | `unshare -rn bash -c 'python3 scripts/course_tools/lo_up.py && <static tools> && pytest'` | PASS |

## Lessons

| Lesson | Solution | Starter | Mistakes / alternative | Notes |
|---|---|---|---|---|
| core/first-apply | PASS (4/4) | fails as expected (4/4 checks fail) | 3 fail as expected, 1 passes |  |
| core/variables | PASS (4/4) | fails as expected (3/4 checks fail) | 3 fail as expected, 1 passes |  |
| core/dependencies | PASS (4/4) | fails as expected (3/4 checks fail) | 2 fail as expected, 1 passes |  |
| core/providers-and-locks | PASS (4/4) | fails as expected (2/4 checks fail) | 3 fail as expected, 1 passes |  |
| core/count-shift | PASS (5/5) | fails as expected (3/5 checks fail) | 3 fail as expected, 1 passes |  |
| core/conditions | PASS (5/5) | fails as expected (3/5 checks fail) | 3 fail as expected, 1 passes |  |
| core/replace-order | PASS (4/4) | fails as expected (2/4 checks fail) | 3 fail as expected, 1 passes |  |
| core/modules | PASS (5/5) | fails as expected (3/5 checks fail) | 3 fail as expected, 1 passes |  |
| core/testing | PASS (3/3) | fails as expected (2/3 checks fail) | 3 fail as expected, 1 passes |  |
| state/surgery | PASS (5/5) | fails as expected (3/5 checks fail) | 3 fail as expected, 1 passes |  |
| state/drift | PASS (5/5) | fails as expected (4/5 checks fail) | 3 fail as expected, 1 passes |  |
| state/lost-state | PASS (5/5) | fails as expected (3/5 checks fail) | 3 fail as expected, 1 passes |  |
| state/handover | PASS (6/6) | fails as expected (3/6 checks fail) | 3 fail as expected, 1 passes |  |
| state/kubernetes-backend | PASS (5/5) | fails as expected (2/5 checks fail) | 3 fail as expected, 1 passes |  |
| state/locks | PASS (4/4) | fails as expected (4/4 checks fail) | 3 fail as expected, 1 passes |  |
| state/ci-plans | PASS (6/6) | fails as expected (6/6 checks fail) | 3 fail as expected, 1 passes |  |
| openshift/provider-auth | PASS (3/3) | fails as expected (2/3 checks fail) | 3 fail as expected, 1 passes |  |
| openshift/project-annotations | PASS (3/3) | fails as expected (1/3 checks fail) | 3 fail as expected, 1 passes |  |
| openshift/deploy-app | PASS (4/4) | fails as expected (2/4 checks fail) | 3 fail as expected, 1 passes |  |
| openshift/quota | PASS (3/3) | fails as expected (3/3 checks fail) | 2 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/scc | PASS (3/3) | fails as expected (2/3 checks fail) | 3 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/rollout | PASS (3/3) | fails as expected (3/3 checks fail) | 2 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/config-rollout | PASS (3/3) | fails as expected (1/3 checks fail) | 3 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/secrets | PASS (4/4) | fails as expected (2/4 checks fail) | 2 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/hpa | PASS (4/4) | fails as expected (2/4 checks fail) | 3 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/manifest-ownership | PASS (4/4) | fails as expected (4/4 checks fail) | 2 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/crd-stages | PASS (5/5) | fails as expected (4/5 checks fail) | 3 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/network-policy | PASS (4/4) | fails as expected (3/4 checks fail) | 3 fail as expected, 1 passes |  |
| openshift/pvc-replace | PASS (4/4) | fails as expected (3/4 checks fail) | 3 fail as expected, 1 passes | re-run after the provider-cache fix |
| openshift/helm | PASS (4/4) | fails as expected (1/4 checks fail) | 2 fail as expected, 1 passes |  |
| design/env-layout | PASS (4/4) | fails as expected (1/4 checks fail) | 2 fail as expected, 1 passes |  |

The quiz lesson `design/boundaries` is graded by its questions, not by checks: its setup was run,
and its live question (the state Secret's name) was graded correct with the real name and wrong
with a near miss.

## Incidents

| Incident | Fault applied | Evidence during fault | Evidence when healthy | Start-time answer |
|---|---|---|---|---|
| terraform-incidents/payments-permission-denied | `ci-apply:namespace-labels`, `pod-restart:payments` | PASS | FAILS as expected | recorded start within 2 s of the CI run's start (tolerance 90 s) |
| terraform-incidents/capacity-dips | `oc-create:hpa-shop`, `ci-apply:docs-only` | PASS | FAILS as expected | within 10 s of the first drop in ready replicas |
| terraform-incidents/stuck-lock | `ci-apply-killed`, `ci-apply:docs-only` | PASS | FAILS as expected | within 9 s of the lock Lease's creation |
| terraform-incidents/legacy-cleanup | `ci-apply:remove-legacy`, `ci-apply:docs-only` | PASS | FAILS as expected | within 14 s of the first failed request to the shop |
| terraform-incidents/staging-in-prod | `ci-apply:wrong-varfile` | PASS | FAILS as expected | within 6 s of the CI run's start |
| terraform-incidents/hardening-503 | `ci-apply:module-bump` | PASS | FAILS as expected | within 2 s of the CI run's start |
| terraform-incidents/config-not-live | `ci-apply:configmap-only` | PASS | FAILS as expected | within 2 s of the CI run's start; every pod started before it (the proof answer) |

Each drill also checks its answers on the live system: the commit and CI log that caused it, the
objects the fault left (an HPA on the cluster and none in the repository; a default-deny
NetworkPolicy and an allow rule for the same namespace only; a ConfigMap with the new value read
through `env_from`), and resets in 3–57 s afterwards.

## Failures found and fixed

| What failed | Cause | Fix |
|---|---|---|
| 9 openshift lessons in the first full run (`Failed to install provider ... open`) | Every workspace shared one `plugin_cache_dir`, and Terraform's cache isn't safe for concurrent `terraform init`. With several suites running, inits raced. A class of learners would hit the same. | The image ships an unpacked provider mirror (`deploy/terraform/unpack-mirror.sh`); `terraform init` symlinks providers from it, and there is no plugin cache. All 9 pass on re-run. No check changed. |
| stuck-lock: two answers ("killed mid-apply"; "changes may be live and not in state") were false on the live system | The CI job's plan takes the state lock too, and the runner was killed on the first lock it saw: the plan's. Nothing had been applied. | The killer watches the lock Lease and kills when it gains a holder after the saved plan exists, so the stuck lock is the apply's. The Lease now names `OperationTypeApply`; passed three runs in a row. |
| core/conditions `bad-replicas` passed without an upper bound | With existing state, `replicas=11` planned a replacement, and the check's grep for "No changes\|will be created" didn't match it | The check requires both out-of-range plans to fail. Tightened, not loosened. |
| openshift/project-annotations `still-managed` passed for any configuration | Its `sed` renamed every `"payments"`, including the resource label, so the plan always mentioned the annotation | Edits only the annotation line and requires an in-place change. Tightened. |
| openshift/network-policy: "allow from any namespace" and "allow the Service port" mistakes passed | NetworkPolicy isn't enforced in this sandbox, so the traffic probe can't catch them | Two checks on the policy itself (`scope`, `pod-port`), alongside the canary-aware traffic probe |
| deploy-app, network-policy: an alternative failed the https check | A new Route can answer 503 for longer than 15 s | The check retries for about 60 s; its condition is unchanged |
| Mistake cases of task lessons ran on the starter | `verify_lessons.py` never saved a case's files for task lessons | It saves the files a case changes, as the solution path does |
| Image build | Docker Hub rate limit (429) on base images | Built with `--build-arg REGISTRY=mirror.gcr.io/`, as the README documents. Not a defect. |
| core/testing comment and hint | Said the content is "only known after apply"; the assertion on its prefix also passes at plan (Terraform tracks an unknown string's literal prefix) | Comment and hint say so precisely |
| UI (phase 7) | See `course/ui-review.md`: literal backticks in titles, mid-word wrapping, a stale setting name, blank page scroll from the editor's tooltip host, icon-only tabs without names | Fixed and re-shot |

## Not verified

| Item | Why not | How to verify |
|---|---|---|
| `docker compose up` with the default components (MicroShift service plus lab and runner containers) | Starting the privileged MicroShift container needs approval in this sandbox; one approved run was used to create the cluster these tests ran on. The lab image itself was run (air-gap test) against that cluster. | `./lab up` on a Docker host, then `./lab test --mistakes` and `./lab incidents`; the CI `e2e` job does this. |
| Accounts and progress against a real Postgres | No database in this sandbox; the tests skip the Postgres variant without `TF_LAB_TEST_DATABASE_URL` | The CI `server` job runs them against `postgres:17-alpine`. |
| Deployment chart | The lab has no Helm chart; Compose plus MicroShift is the deployment | Not applicable. |
| Lesson and incident suites with no network at all | The cluster is a separate host, so with networking disabled there is nothing to grade against. The air-gap test (cluster reachable, internet not) covers the offline promise. | Not applicable. |
| NetworkPolicy enforcement (hardening-503's 503s, network-policy's traffic probe denying) | The sandbox CNI doesn't enforce policy; the lessons detect this with a canary and fall back to checking the policy objects | On a cluster that enforces NetworkPolicy, run `verify_lessons.py openshift/network-policy` and `incident_suite.py terraform-incidents/hardening-503`, and expect the shop's availability to drop during the drill. |
| `check_sources.py` in CI | It reads `target/` (source copies without history), which isn't committed | Run locally (above). |
| The CI workflow itself | Written (`.github/workflows/ci.yml`); not yet run on GitHub | Push to the default branch or open a PR. |
