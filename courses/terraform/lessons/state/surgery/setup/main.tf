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

resource "kubernetes_config_map_v1" "cfg" {
  metadata {
    name      = "app-config"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    currency = "EUR"
    timeout  = "30s"
  }
}

resource "kubernetes_config_map_v1" "legacy_flags" {
  metadata {
    name      = "legacy-flags"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    new_checkout = "false"
  }
}
