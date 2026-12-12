---
title: The change that empties a volume
summary: Spot a PVC change that forces replacement, do the part that updates in place, and guard the claim with prevent_destroy.
kind: config
stage: failure
minutes: 10
concepts: [persistent-data, prevent-destroy]
assumes: [openshift/deploy-app]
sources:
  - target/terraform-provider-kubernetes/kubernetes/resource_kubernetes_persistent_volume_claim_v1.go#resourceKubernetesPersistentVolumeClaimV1
  - target/terraform/internal/configs/resource.go:64
runtime: {timeout: 240}
setup:
  run:
    - terraform init -input=false -no-color
    - terraform apply -auto-approve -input=false -no-color
    - >-
      oc run writer -n $WS-orders --restart=Never --image=localhost/kestrel/web:1.0
      --overrides='{"apiVersion":"v1","spec":{"volumes":[{"name":"d","persistentVolumeClaim":{"claimName":"orders"}}],"containers":[{"name":"c","image":"localhost/kestrel/web:1.0","command":["sh","-c","echo 4711 orders > /data/orders.txt"],"volumeMounts":[{"name":"d","mountPath":"/data"}]}]}}'
    - oc wait pod/writer -n $WS-orders --for=jsonpath='{.status.phase}'=Succeeded --timeout=120s
    - oc delete pod writer -n $WS-orders --wait=true
  clean: true
  remember:
    - {kind: persistentvolumeclaim, namespace: "{ws}-orders", name: orders}
commands:
  - terraform plan
  - oc get pvc,pv -n {ws}-orders
checks:
  - id: same-claim
    type: k8s
    title: The orders claim is the original one, now labelled for backup
    kind: persistentvolumeclaim
    namespace: "{ws}-orders"
    name: orders
    same_uid: true
    expect: {'metadata.labels["kestrel.io/backup"]': daily}
    hint: "Read the plan before applying: `must be replaced` next to `metadata.0.name`. A PVC can't be renamed; the new one would get an empty volume."
  - id: data
    type: probe
    title: The orders data is still on the volume
    run: |
      oc delete pod reader -n $WS-orders --ignore-not-found --wait=true >/dev/null
      oc run reader -n $WS-orders --restart=Never --image=localhost/kestrel/web:1.0 --overrides='{"apiVersion":"v1","spec":{"volumes":[{"name":"d","persistentVolumeClaim":{"claimName":"orders"}}],"containers":[{"name":"c","image":"localhost/kestrel/web:1.0","command":["cat","/data/orders.txt"],"volumeMounts":[{"name":"d","mountPath":"/data"}]}]}}' >/dev/null
      oc wait pod/reader -n $WS-orders --for=jsonpath='{.status.phase}'=Succeeded --timeout=90s >/dev/null
      got=$(oc logs reader -n $WS-orders); oc delete pod reader -n $WS-orders --wait=false >/dev/null
      echo "orders.txt: $got"
      [ "$got" = "4711 orders" ]
    timeout: 150
    fail: "`orders.txt` is gone: the claim was replaced, and the new one is on an empty volume."
  - id: guarded
    type: probe
    title: A replacing change is refused at plan time
    run: terraform plan -input=false -no-color -var claim_name=orders-renamed
    exit: nonzero
    output_regex: "Instance cannot be destroyed"
    fail: "`terraform plan -var claim_name=orders-renamed` would replace the claim without complaint. Add `lifecycle { prevent_destroy = true }`."
  - id: clean
    type: plan
    title: The plan is clean
    no_changes: true
hints:
  - "Press **Plan** first. `-/+ destroy and then create replacement`, with `# forces replacement` on the name."
  - "Labels update in place; the name, access modes and storage class force a new claim. Keep `claim_name = \"orders\"` and keep the label."
  - "`lifecycle { prevent_destroy = true }` makes any plan that would destroy the claim fail, including a replacement."
---

A **PersistentVolumeClaim (PVC)** is a stateful binding to storage. While `labels`, `annotations`, and (on supporting StorageClasses) storage size increases can update in place, Kubernetes treats a PVC's core identity as **immutable**: `metadata.name`, `spec.access_modes`, `spec.storage_class_name`, and `spec.volume_name` cannot be changed after creation.

In the Kubernetes provider schema, those fields are `ForceNew`. Changing any of them causes Terraform to plan a **replacement** (`-/+ destroy and then create replacement`):

```text
  # kubernetes_persistent_volume_claim_v1.orders must be replaced
-/+ resource "kubernetes_persistent_volume_claim_v1" "orders" {
      ~ metadata {
          ~ name = "orders" -> "orders-data" # forces replacement
```

Replacing a PVC does not rename the volume — it deletes the old claim and creates a brand-new one that binds a fresh, **empty** PersistentVolume. If the StorageClass reclaim policy is `Delete`, the old volume and its data are wiped immediately. If the policy is `Retain`, the old volume is left `Released` and unreachable by the workload until an administrator intervenes manually.

## Guarding volumes with `prevent_destroy`

In a busy pipeline, a single `# forces replacement` line is easy to overlook. Any resource that backs persistent data should carry a `prevent_destroy` lifecycle guard:

```hcl
resource "kubernetes_persistent_volume_claim_v1" "db" {
  metadata {
    name      = "payments-db"
    namespace = kubernetes_namespace_v1.payments.metadata[0].name
    labels    = { "kestrel.io/backup" = "daily" } # updates in place
  }
  spec {
    access_modes = ["ReadWriteOnce"]
    resources {
      requests = { storage = "1Gi" }
    }
  }

  lifecycle {
    # Any plan that would destroy or replace this PVC fails with
    # "Instance cannot be destroyed".
    prevent_destroy = true
  }
}
```

With `prevent_destroy = true`, Terraform rejects *any* plan that would destroy or replace the PVC before a single API call is sent. Changing a live claim's name or storage class then becomes a deliberate migration rather than an accidental edit: create the new claim alongside the old one, copy the data with a Job (or restore from a snapshot), point the application at the new claim, and only then remove `prevent_destroy` in a reviewed change to retire the old claim.

## Production hazards

- **`create_before_destroy` does not save data**: Creating the replacement PVC first still binds a brand-new empty volume and deletes the original claim with your data.
- **Code guard, not cluster RBAC**: `prevent_destroy` protects against accidental Terraform plans and applies, so removing it goes through code review — but it does not block `oc delete pvc` or someone removing the `lifecycle` block and running `terraform destroy`.

## Do it

Setup has already provisioned the `orders` PVC in `{ws}-orders` and written `orders.txt` to its volume. Your starter `main.tf` reflects ticket STOR-88: it changes `claim_name`'s default to `"orders-data"` and adds the `kestrel.io/backup = "daily"` label.

1. Run `terraform plan` **before** pressing **Run** and inspect the `-/+` replacement caused by `metadata.0.name`.
2. Keep the safe in-place backup label, but set `var.claim_name`'s default back to `"orders"` so the existing claim is not replaced.
3. Add `lifecycle { prevent_destroy = true }` to `kubernetes_persistent_volume_claim_v1.orders`.
4. Press **Run** to apply the label in place, then confirm with `terraform plan` and `oc get pvc,pv -n {ws}-orders` that the original claim and its data remain intact.
