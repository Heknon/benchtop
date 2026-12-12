terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {
  ignore_annotations = ["^openshift\\.io/sa\\.scc\\.", "^security\\.openshift\\.io/"]
}

locals {
  group = "${var.ws}.lab.example"
}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

# Two promotions for the shop. Their kind comes from the CRD that crds/
# installs; this configuration can only plan once that exists.
resource "kubernetes_manifest" "promotion" {
  for_each = { spring = 10, members = 15 }

  manifest = {
    apiVersion = "${local.group}/v1"
    kind       = "Promotion"
    metadata = {
      name      = each.key
      namespace = kubernetes_namespace_v1.shop.metadata[0].name
    }
    spec = {
      code     = upper(each.key)
      discount = each.value
    }
  }
}
