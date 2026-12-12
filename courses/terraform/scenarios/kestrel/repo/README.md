# kestrel-platform

Terraform for kestrel's OpenShift projects and apps.

- `default` workspace: production (`prod.tfvars`)
- `staging` workspace: staging (`staging.tfvars`)

CI plans every merge to `main`, saves the plan, and applies it. Logs are in `ci/runs/`.
State lives in the cluster: Secrets `tfstate-<workspace>-kestrel` in `tf-state`.

Don't apply from your laptop. Open a pull request.
