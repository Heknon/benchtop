---
title: Plan, read, apply
summary: Write a two-resource configuration, save a plan, read it, and apply exactly that plan.
kind: config
stage: happy
minutes: 8
concepts: [core-workflow, provider-requirements, saved-plans]
assumes: []
sources:
  - target/terraform/internal/command/apply.go#ApplyCommand
  - target/terraform/internal/command/jsonplan/plan.go:220
run: terraform init -input=false && terraform plan -out=tfplan
commands:
  - terraform show tfplan
  - terraform apply tfplan
  - terraform state list
checks:
  - id: state
    type: state
    title: State holds the pet and the file
    where: {type: local_file, address: local_file.pet}
    hint: Add a `local_file` resource named `pet`, Run (which plans), then apply the saved plan in the console.
  - id: content
    type: probe
    title: pet.txt holds the name Terraform generated
    run: test -s pet.txt && test "$(cat pet.txt)" = "$(terraform output -raw pet_name)"
    fail: pet.txt and the `pet_name` output differ. Write `random_pet.name.id` into the file, and add the `pet_name` output.
  - id: saved-plan
    type: console
    title: You applied the saved plan, not a fresh one
    regex: terraform apply .*tfplan\b
    before: terraform plan .*-out
    hint: In the console, run `terraform apply tfplan`. Applying a saved plan does exactly what you read, nothing else.
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "`local_file` takes `filename` and `content`. Use `path.module` for the current directory: `filename = \"${path.module}/pet.txt\"`."
  - "Setting `content = random_pet.name.id` does two jobs: it passes the generated name and tells Terraform to create `random_pet.name` before `local_file.pet`."
  - "Press **Run** to execute `terraform init` and `terraform plan -out=tfplan`, then run `terraform show tfplan` and `terraform apply tfplan` in the console."
---

Terraform is declarative: you describe the end state you want in `.tf` files, and
Terraform works out the steps to get there by comparing three things:

```text
  .tf config (desired state)
         │
         ▼  plan compares
  terraform.tfstate (what Terraform manages) ◄──► real world (files, APIs)
```

Every change follows the same three-step workflow:

1. **Init (`terraform init`)** reads `required_providers` in the `terraform` block,
   downloads the matching provider plugins (here from the lab's local mirror), and
   records exact versions and checksums in `.terraform.lock.hcl`.
2. **Plan (`terraform plan -out=tfplan`)** refreshes state, computes the diff
   without changing anything, and saves the exact actions to `tfplan`:
   `+` create, `~` update in place, `-` destroy, `-/+` replace.
3. **Apply (`terraform apply tfplan`)** executes *only* the saved plan, with no
   re-planning and no interactive prompt. Pipelines rely on saved plans so what
   was reviewed is guaranteed to be what runs.

After `apply`, Terraform writes `terraform.tfstate` with the IDs and attributes of
every managed resource. That state file—not your `.tf` files—is how Terraform
remembers `random_pet.name` already exists and keeps the same name on future runs.

## Resources and outputs

A `resource` block declares something Terraform manages (`resource "<TYPE>" "<NAME>"`),
and an `output` block exposes a value after `apply`:

```hcl
resource "local_file" "notice" {
  filename = "${path.module}/notice.txt" # path.module is this directory
  content  = random_pet.name.id          # references another resource's attribute
}

output "notice_path" {
  value = local_file.notice.filename     # read later with `terraform output`
}
```

Referencing `random_pet.name.id` inside `local_file` tells Terraform to create the
pet first and wait for its generated ID before writing the file. You do not need to
specify resource order manually.

> [!TIP]
> Avoid running plain `terraform apply` here: it generates a brand-new plan instead
> of executing `tfplan`. If you edit `main.tf` after planning, press **Run** again
> so `tfplan` reflects your latest edits before you apply it.

## Do it

The starter already configures the `random` and `local` providers and declares
`resource "random_pet" "name"`.

1. Add a `local_file` resource named `pet` whose `filename` is
   `"${path.module}/pet.txt"` and whose `content` is `random_pet.name.id`.
2. Add an `output` named `pet_name` returning `random_pet.name.id`.
3. Press **Run** (this runs `terraform init` and `terraform plan -out=tfplan`),
   then inspect and apply the saved plan in the console:

```bash
terraform show tfplan
terraform apply tfplan
terraform state list
```

4. Press **Run** one more time. The plan should report *No changes*—the pet keeps
   its original name because `terraform.tfstate` remembers it.
