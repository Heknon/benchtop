---
title: Connect to the cluster, then a second context
summary: Point the kubernetes provider at a kubeconfig context, and add an aliased provider for a second identity that owns a different namespace.
kind: config
stage: failure
minutes: 10
concepts: [k8s-provider-auth, provider-aliases]
assumes: [core/first-apply]
sources:
  - target/terraform-provider-kubernetes/kubernetes/provider.go:97
  - target/terraform-provider-kubernetes/kubernetes/provider.go:104
setup:
  lab:
    - oc delete namespace team-{ws} --ignore-not-found --wait=true --timeout=90s
    - oc create namespace team-{ws} && oc label namespace team-{ws} tf-lab/ws={ws}
    - oc create serviceaccount deployer -n team-{ws}
    - oc create rolebinding deployer-admin --clusterrole=admin --serviceaccount=team-{ws}:deployer -n team-{ws}
    - oc delete clusterrolebinding tf-lab-crd-read-{ws} --ignore-not-found && oc create clusterrolebinding tf-lab-crd-read-{ws} --clusterrole=tf-lab-crd-reader --serviceaccount=team-{ws}:deployer && oc label clusterrolebinding tf-lab-crd-read-{ws} tf-lab/ws={ws}
    - mkdir -p kube && cp .lab/kubeconfig kube/config && chmod 600 kube/config
    - oc config --kubeconfig=kube/config set-credentials team-deployer --token="$(oc create token deployer -n team-{ws} --duration=24h)"
    - oc config --kubeconfig=kube/config set-context team --cluster=lab --user=team-deployer --namespace=team-{ws}
commands:
  - oc config get-contexts --kubeconfig=kube/config
  - oc auth can-i create configmaps -n team-{ws}
  - oc --context=team --kubeconfig=kube/config auth can-i create configmaps -n team-{ws}
checks:
  - id: own
    type: k8s
    title: Your identity created `{ws}-web` and its ConfigMap
    kind: configmap
    namespace: "{ws}-web"
    name: settings
    expect: {data.log_level: info}
    hint: "Only your own identity may create `{ws}-web`. Keep the default provider on context `lab`, and add the deployer as a second configuration with an `alias`."
  - id: release
    type: k8s
    title: The deployer created `release` in `team-{ws}`
    kind: configmap
    namespace: "team-{ws}"
    name: release
    expect: {data.version: 1.4.2}
    hint: "Your identity is forbidden in `team-{ws}`. Add `provider \"kubernetes\" { alias = \"team\" ... config_context = \"team\" }` and set `provider = kubernetes.team` on the resource."
  - id: notes
    type: k8s
    title: The deployer created `notes` with `kubernetes_manifest` too
    kind: configmap
    namespace: "team-{ws}"
    name: notes
    expect: {data.owner: team}
    hint: "`kubernetes_manifest` takes `provider = kubernetes.team` like any resource."
hints:
  - "Run `oc config get-contexts --kubeconfig=kube/config` to see both contexts: `lab` is your workspace identity, and `team` is the `deployer` ServiceAccount."
  - "A second `provider \"kubernetes\"` block without an `alias` is a duplicate configuration error. Give it `alias = \"team\"`, then point resources at it with `provider = kubernetes.team` (unquoted)."
  - "Run the two `oc auth can-i` commands to compare permissions: your `lab` identity is blocked in `team-{ws}` by an admission policy, while `team` is allowed."
---

Every `provider "kubernetes"` block represents **one API server and one
identity**. Just like `oc`, the provider can read both from a kubeconfig file
that holds clusters, user credentials (tokens or client certificates), and
**contexts** pairing a cluster with a user:

```hcl
provider "kubernetes" {
  config_path    = "${path.module}/kube/config"
  config_context = "lab" # selects the cluster + user pair from the kubeconfig
}
```

If you omit `config_path`, the provider falls back to the `KUBE_CONFIG_PATH`
environment variable. Note that it does **not** read `KUBECONFIG` the way `oc`
and `kubectl` do—a common surprise when moving from the CLI to Terraform. In CI
pipelines you will often skip kubeconfig files altogether and pass `host`,
`token`, and `cluster_ca_certificate` directly.

## Managing two identities with provider aliases

A single Terraform configuration frequently needs to cross a trust boundary:
two clusters, two regions, or—as in this lab—two ServiceAccounts with different
RBAC scopes. To configure a second identity for the same provider type, add a
second `provider` block with an **`alias`**, then bind individual resources to
it using the `provider` meta-argument:

```hcl
provider "kubernetes" {
  alias          = "billing"
  config_path    = "${path.module}/kube/config"
  config_context = "billing"
}

resource "kubernetes_config_map_v1" "rates" {
  provider = kubernetes.billing # unquoted reference: <provider>.<alias>

  metadata {
    name      = "rates"
    namespace = "billing-${var.ws}"
  }
  data = { currency = "USD" }
}
```

Any resource without a `provider` argument uses the default (unaliased)
provider block. Do **not** switch the default provider to the second context:
resources that still belong to the first identity would lose access.

In this workspace, an admission policy restricts your default `lab` identity to
namespaces named `{ws}-*`. Meanwhile, the lab created a separate namespace
`team-{ws}` owned by a `deployer` ServiceAccount and wrote a `team` context for
it into `kube/config`. Only the `team` context can write to `team-{ws}`.

## Typed resources vs. `kubernetes_manifest`

Both typed resources (like `kubernetes_config_map_v1`) and raw
`kubernetes_manifest` resources accept `provider = kubernetes.<alias>`.
However, `kubernetes_manifest` places stricter demands on the identity you give
it:

> [!WARNING]
> `kubernetes_manifest` talks to the API server during **`terraform plan`** to
> fetch the OpenAPI schema for the object's `apiVersion` and `kind`. Even for a
> core resource like a `ConfigMap`, it lists `customresourcedefinitions` at
> cluster scope. A broken provider fails the plan immediately, and a
> namespace-only ServiceAccount without cluster-wide CRD read access fails with
> *"cannot list resource customresourcedefinitions ... at the cluster scope"*.
> In this lab, `deployer` already has that ClusterRoleBinding.

## Do it

The starter file defines four resources: namespace `{ws}-web` and ConfigMap
`settings` (which belong to your default `lab` identity), plus `release`
(`kubernetes_config_map_v1`) and `notes` (`kubernetes_manifest`) targeting
`team-{ws}`.

1. Press **Run** first and read the admission error—and run the `oc config` and
   `oc auth can-i` commands in the console to verify what each context can do.
2. Add an aliased `provider "kubernetes"` block for the `team` context in
   `kube/config` while keeping the default `lab` provider untouched.
3. Point both `release` and `notes` at the aliased provider, then press **Run**.
4. Once the apply succeeds, press **Run** one more time and inspect the plan
   for `{ws}-web`: Terraform already wants to modify the namespace you just
   created. That sets up the next lesson.

