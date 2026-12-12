---
title: Why replacement order matters
summary: Make a replacement create the new object before deleting the old one, and see why that needs a unique name.
kind: config
stage: failure
minutes: 10
concepts: [create-before-destroy, forced-replacement]
assumes: [core/first-apply]
sources:
  - target/terraform/internal/configs/resource.go:63
commands:
  - terraform plan -var app_version=2.0
  - ls out/
checks:
  - id: order
    type: plan
    title: A new version is created before the old one is deleted
    vars: {app_version: "2.0"}
    where: {address: local_file.release, action: replace, replace_order: create-first}
    count: 1
    hint: "`terraform plan -var app_version=2.0` shows `-/+` (delete, then create). Add `lifecycle { create_before_destroy = true }`: the plan then shows `+/-`."
  - id: survives
    type: probe
    title: After the upgrade, exactly one release file, with 2.0 in it
    run: terraform apply -auto-approve -input=false -no-color -var app_version=2.0 >/dev/null && ls out/ && test "$(ls out | grep -c '^release.*\.conf$')" = 1 && grep -q 'version=2.0' out/release*.conf
    fail: "After applying 2.0 there should be exactly one release file, holding version=2.0. With the same filename, create-before-destroy writes the new file and then deletes the old object, which is the same path."
  - id: name-pattern
    type: probe
    title: The file still matches what the server reads (release-*.conf)
    run: ls out/release-*.conf
    fail: "The server only reads `out/release-*.conf`. Keep that pattern and put the version in the name: `release-${var.app_version}.conf`."
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "Run `terraform plan -var app_version=2.0` first. Because `local_file` cannot update content in place, the plan shows `-/+` (`# forces replacement`): destroy first, then create."
  - "Adding `lifecycle { create_before_destroy = true }` flips the order to `+/-`, but if both the old and new resource share `out/release.conf`, destroying the old resource deletes the new file."
  - "Give each version its own filename matching `out/release-*.conf`, such as `\"${path.module}/out/release-${var.app_version}.conf\"`."
---

Some attributes cannot be updated in place. Changing a Kubernetes PVC's storage
class, a TLS certificate's subject, or a `local_file`'s `content` forces
**replacement**. In `terraform plan`, you see `-/+` alongside `# forces replacement`.

## Default order vs. `create_before_destroy`

By default, Terraform **destroys the old object before creating the new one**.
When a web server reads that file on every request, the gap between delete and
create is an outage. Adding `lifecycle { create_before_destroy = true }` reverses
the sequence (`+/-` in the plan)—but it introduces a subtle requirement: during
the handoff, **both objects exist at the same time**.

```text
Default (-/+):
  delete old ──► [GAP: no release file!] ──► create new

create_before_destroy with SAME filename (+/-):
  overwrite release.conf ──► delete old (same path!) ──► [FILE GONE!]

create_before_destroy with UNIQUE filename (+/-):
  create release-2.0.conf ──► (both exist briefly) ──► delete release-1.0.conf
```

With a fixed name, one of two bad things happens:
- An API that enforces uniqueness (like a Kubernetes namespace) rejects the create
  with `AlreadyExists`.
- A resource that overwrites in place (like `local_file`) writes the new content
  to the same path, and then the destroy step deletes that path—leaving no file at
  all.

## Pairing `create_before_destroy` with a unique name

Include something that changes per version—a version string, a content hash, a
`random_id` with `keepers`, or Kubernetes `generate_name`—so the new object can
coexist beside the old one:

```hcl
resource "local_file" "config" {
  filename = "${path.module}/out/kestrel-${var.release}.conf"
  content  = "release=${var.release}\n"

  lifecycle {
    create_before_destroy = true
  }
}
```

> [!NOTE]
> `create_before_destroy` propagates upstream: Terraform automatically applies
> create-before-destroy ordering to any resource that this resource depends on,
> because dependencies must stay alive until the replacement is created.

## Do it

The starter writes `out/release.conf` with default `app_version = "1.0"`. The web
server reads any file matching `out/release-*.conf`.

1. Press **Run** to apply version `1.0`, then preview an upgrade in the console:

```bash
terraform plan -var app_version=2.0
```

   Notice the `-/+` (destroy-then-create) action.
2. Update `local_file.release` in `main.tf` to:
   - use a version-specific filename matching `out/release-*.conf`
     (`"${path.module}/out/release-${var.app_version}.conf"`), and
   - set `lifecycle { create_before_destroy = true }`.
3. Press **Run**, then run `terraform plan -var app_version=2.0` again to confirm
   the plan now shows `+/-` (create-then-destroy), and check `ls out/`.
