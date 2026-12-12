---
title: Order without `depends_on`
summary: Find why a configuration that works on your machine fails from empty, and fix the ordering with a reference instead of `depends_on`.
kind: config
stage: failure
minutes: 8
concepts: [dependency-graph]
assumes: [core/first-apply]
sources:
  - target/terraform/internal/command/graph.go#GraphCommand
setup:
  run:
    - mkdir -p out && printf 'release=old-build\n' > out/config.txt
commands:
  - cat out/summary.txt out/config.txt
  - terraform graph
checks:
  - id: current
    type: probe
    title: The summary describes the current config
    run: test -s out/summary.txt && test "$(cat out/summary.txt)" = "summary of $(cat out/config.txt)"
    fail: "`out/summary.txt` doesn't match `out/config.txt`. The data source read the file before Terraform rewrote it."
  - id: from-empty
    type: probe
    title: A build from empty works, with 10 operations at a time
    run: rm -rf out terraform.tfstate terraform.tfstate.backup && terraform apply -auto-approve -input=false -parallelism=10 -no-color && test "$(cat out/summary.txt)" = "summary of $(cat out/config.txt)"
    timeout: 120
    fail: "From an empty directory, the apply fails or the summary is wrong. Without `out/config.txt`, the data source has nothing to read at plan time."
  - id: no-depends-on
    type: files
    title: The order comes from a reference, not `depends_on`
    path: main.tf
    not_regex: depends_on
    fail: "`depends_on` works, but it hides why the order matters and makes the data source read at apply time on every plan. Refer to `local_file.config.filename` instead."
  - id: clean
    type: plan
    title: Nothing left to do
    no_changes: true
hints:
  - "Press **Run** first, then run `cat out/summary.txt out/config.txt`. Notice that `summary.txt` still mentions `old-build`."
  - "A `data` block reads during `plan` whenever all of its arguments are already known. A literal path string is always known."
  - "Set `filename = local_file.config.filename` on `data \"local_file\" \"config\"` so Terraform creates an edge from the resource to the data source."
---

Terraform does not execute blocks from top to bottom. Instead, it parses every
reference (`random_pet.release.id`, `local_file.config.filename`) to build a
directed **dependency graph**, then walks independent branches in parallel. You can
inspect that graph at any time with `terraform graph`.

## Why literal paths break ordering

When two blocks repeat the same literal string, Terraform sees no relationship
between them:

```text
Broken (literal path — two disconnected branches):
  random_pet.release ──► local_file.config
  data.local_file.config ──► local_file.summary

Fixed (attribute reference — one ordered chain):
  random_pet.release ──► local_file.config ──► data.local_file.config ──► local_file.summary
```

Data sources add a second twist: **Terraform reads a `data` source during `plan`
whenever all of its arguments are already known.** Because `"${path.module}/out/config.txt"`
is a literal string, Terraform reads `out/config.txt` *before* `local_file.config`
is written:

- If a stale `out/config.txt` happens to sit on disk from an earlier run, the plan
  succeeds silently and builds a summary from yesterday's data.
- From a clean directory (like a fresh CI runner), `out/config.txt` does not exist
  yet, so `plan` crashes immediately.

## Referencing attributes instead of `depends_on`

Replacing the literal path with an attribute of the producing resource both passes
the value and adds the graph edge:

```hcl
resource "local_file" "manifest" {
  filename = "${path.module}/out/manifest.txt"
  content  = "service=shop\n"
}

data "local_file" "manifest" {
  filename = local_file.manifest.filename # edge: waits until manifest is written
}
```

Because `local_file.manifest` is being created or replaced, Terraform defers reading
`data.local_file.manifest` until the apply phase, right after the file exists. Once
the file is stable, later plans can read it normally at plan time again.

> [!WARNING]
> Avoid `depends_on = [local_file.config]` on a data source. `depends_on` tells
> Terraform that the data source depends on *everything* about the target, forcing
> it to defer the read to apply time on **every** future plan—even when nothing
> changed. Reserve `depends_on` for hidden side effects that cannot be expressed as
> an attribute reference.

## Do it

The workspace starts with a stale `out/config.txt` containing `release=old-build`,
and `data "local_file" "config"` repeats the literal path.

1. Before editing anything, press **Run**, then inspect the mismatch in the console:

```bash
cat out/summary.txt out/config.txt
```

2. Update `data "local_file" "config"` in `main.tf` to reference `local_file.config`
   instead of repeating the path, without using `depends_on`.
3. Press **Run** again and verify `out/summary.txt` matches `out/config.txt`. The
   checks also wipe the workspace and rebuild from scratch with `-parallelism=10`.
