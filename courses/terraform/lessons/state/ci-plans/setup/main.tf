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

resource "kubernetes_config_map_v1" "flags" {
  metadata {
    name      = "flags"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    new_checkout = "false"
  }
}

resource "kubernetes_config_map_v1" "prices" {
  metadata {
    name      = "prices"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    currency = "EUR"
  }
}
