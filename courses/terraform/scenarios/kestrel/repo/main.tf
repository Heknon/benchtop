locals {
  env    = terraform.workspace == "default" ? "prod" : terraform.workspace
  prefix = local.env == "prod" ? "kestrel" : "kestrel-${local.env}"

  # Projects in this environment. Order matters only to Terraform's count.
  projects = local.env == "prod" ? ["legacy", "shop", "payments"] : ["shop"]
}

resource "kubernetes_namespace_v1" "project" {
  count = length(local.projects)

  metadata {
    name = "${local.prefix}-${local.projects[count.index]}"
    labels = merge(var.labels, {
      "kestrel.io/env"     = local.env
      "kestrel.io/project" = local.projects[count.index]
    })
    annotations = {
      "kestrel.io/owner" = "platform-team"
    }
  }
}

module "project_shop" {
  source    = "./modules/project"
  namespace = "${local.prefix}-shop"

  depends_on = [kubernetes_namespace_v1.project]
}

module "shop" {
  source        = "./modules/app"
  namespace     = module.project_shop.namespace
  image_tag     = var.image_tag
  replicas      = var.replicas
  feature_flags = var.feature_flags
}

module "payments" {
  source    = "./modules/app"
  count     = local.env == "prod" ? 1 : 0
  namespace = "${local.prefix}-payments"
  image_tag = "1.1"
  replicas  = 1
  ledger    = true

  depends_on = [kubernetes_namespace_v1.project]
}
