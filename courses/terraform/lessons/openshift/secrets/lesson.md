---
title: Sensitive is not secret
summary: Get a generated password out of state and plan files, with an ephemeral resource and a write-only Secret attribute.
kind: config
stage: failure
minutes: 12
concepts: [secrets-config, sensitive-values]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_secret_v1.go#resourceKubernetesSecretV1
  - target/terraform/internal/configs/named_values.go:39
  - target/terraform/internal/lang/marks/marks.go#Sensitive
commands:
  - terraform state pull | grep -n -i password
  - terraform output -raw db_password
  - oc get secret db -n {ws}-shop -o jsonpath='{.data.password}' | base64 -d
checks:
  - id: secret
    type: k8s
    title: The `db` Secret holds a password
    kind: secret
    namespace: "{ws}-shop"
    name: db
    expect: {data.password: {absent: false}}
    hint: Keep `kubernetes_secret_v1.db`; only the way the value gets there changes.
  - id: not-in-state
    type: probe
    title: The password is nowhere in state
    run: |
      pw=$(oc get secret db -n $WS-shop -o jsonpath='{.data.password}' | base64 -d)
      [ ${#pw} -ge 16 ] || { echo "the password is only ${#pw} characters"; exit 1; }
      b64=$(printf %s "$pw" | base64 -w0)
      if terraform state pull | grep -q -F -e "$pw" -e "$b64"; then echo "FOUND IN STATE"; exit 1; fi
      echo "not in state"
    fail: The Secret's password appears in `terraform state pull`. `sensitive` hides a value from output; it is still stored.
  - id: not-in-plan
    type: probe
    title: The password is nowhere in a saved plan
    run: |
      pw=$(oc get secret db -n $WS-shop -o jsonpath='{.data.password}' | base64 -d)
      terraform plan -input=false -no-color -out=../p.tfplan >/dev/null
      if terraform show -json ../p.tfplan | grep -q -F "$pw"; then echo "FOUND IN PLAN"; exit 1; fi
      echo "not in plan"
    fail: The password appears in the saved plan's JSON.
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
    hint: An ephemeral value is new on every run. If the plan wants to change the Secret every time, the value is going somewhere it's compared.
hints:
  - "After running the starter, execute `terraform state pull | grep -n -i password`. The plaintext password is stored three times: in `random_password.db`, in `kubernetes_secret_v1.db`, and in `output.db_password`."
  - "Change `resource \"random_password\" \"db\"` to `ephemeral \"random_password\" \"db\"` and reference it as `ephemeral.random_password.db.result`."
  - "Replace `data` on `kubernetes_secret_v1.db` with `data_wo` and `data_wo_revision = 1`, and delete `output \"db_password\"` (outputs cannot hold ephemeral values)."
---

Marking a variable or output `sensitive = true` does only **one** thing: it
hides the value from terminal output by printing `(sensitive value)`. The
plaintext secret is still written into `terraform.tfstate` and into every saved
`.tfplan` file. Anyone who can read the state bucket—or the `tfstate-*` Secret
in a Kubernetes backend—can extract every password in full.

In the starter configuration, the database password lands in state **three
separate times**: inside `random_password.db.result`, inside
`kubernetes_secret_v1.db.data`, and inside `output.db_password`.

## Keeping secrets out of state with `ephemeral` and write-only attributes

Terraform 1.10+ and 1.11+ introduce two features that work together so a secret
never touches state or saved plans:

1. **Ephemeral resources (`ephemeral` blocks):** An `ephemeral` resource (such
   as `ephemeral "random_password"` or a Vault secret lookup) exists **only in
   memory while a single Terraform command runs**. Terraform's language engine
   forbids writing ephemeral values into state, saved plans, outputs, or normal
   resource attributes. You reference them with the `ephemeral.` prefix.
2. **Write-only attributes (`data_wo` + `data_wo_revision`):** On
   `kubernetes_secret_v1`, `data_wo` accepts ephemeral values, sends them to
   the Kubernetes API server during apply, and stores nothing in state or plans.
   Because Terraform never keeps the value, it cannot diff it to detect changes;
   instead, you pass an integer **`data_wo_revision`** to tell Terraform when to
   write a fresh value.

```hcl
ephemeral "random_password" "api_token" {
  length  = 24
  special = false
}

resource "kubernetes_secret_v1" "api" {
  metadata {
    name      = "api"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data_wo = {
    # Reference an ephemeral block with the `ephemeral.` prefix
    token = ephemeral.random_password.api_token.result
  }
  data_wo_revision = 1 # bump to 2 when you want to rotate the Secret
}
```

With this pattern, the generated password lives in exactly one place: the
cluster `Secret` that your application reads.

| Mechanism | Shown in CLI plan output | Stored in state / saved plan |
|---|---|---|
| Plain resource attribute | Yes | Yes |
| `sensitive = true` | No | **Yes (plaintext)** |
| `ephemeral` + `data_wo` | No | No |

> [!NOTE]
> The trade-off for zero-state secrets is **no value drift detection**: if
> someone edits the Secret by hand in OpenShift, `terraform plan` cannot see
> the difference because Terraform never stored the value. To rotate or
> overwrite the Secret, increment `data_wo_revision` and apply.

Also remember to remove any `output` that exports the password: Terraform
rejects ephemeral values in root outputs, and exposing a password in outputs
would put it right back into state.

## Do it

The starter creates namespace `{ws}-shop`, a `random_password.db` resource, a
`kubernetes_secret_v1.db` Secret using `data`, and a `sensitive` output.

1. Press **Run** first, then execute `terraform state pull | grep -n -i password`
   and `terraform output -raw db_password` in the console to see the password
   leaking into state.
2. Convert `random_password.db` to an `ephemeral` resource, switch
   `kubernetes_secret_v1.db` from `data` to `data_wo` (referencing
   `ephemeral.random_password.db.result`) with `data_wo_revision = 1`, and
   remove `output "db_password"`.
3. Press **Run** and verify that the `db` Secret in `{ws}-shop` still holds a
   password, neither state nor a saved plan contains it, and a follow-up plan
   is clean.

