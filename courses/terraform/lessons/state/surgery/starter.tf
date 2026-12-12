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

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

# A teammate's refactor (merged, not applied yet): "cfg" was renamed to
# "settings", and legacy-flags moved to the checkout team's own configuration,
# which already manages it. Plan before you apply anything.
#
# TODO: make the plan clean without deleting or recreating either ConfigMap,
# using terraform state commands (no moved or removed blocks this time).
resource "kubernetes_config_map_v1" "settings" {
  metadata {
    name      = "app-config"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    currency = "EUR"
    timeout  = "30s"
  }
}
