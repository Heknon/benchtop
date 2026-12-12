terraform {
  backend "kubernetes" {
    secret_suffix = "shop"
  }
  required_providers {
    time       = { source = "hashicorp/time", version = "~> 0.14" }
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

resource "kubernetes_config_map_v1" "shop" {
  metadata {
    name      = "shop"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    currency = "EUR"
  }
}

# TODO: this ConfigMap is the change you need to ship. Every plan and apply
# fails with "Error acquiring the state lock". Find out who holds the lock
# and whether it's safe to release it; then release it and apply.
resource "kubernetes_config_map_v1" "release" {
  metadata {
    name      = "release"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    version = "2.3.0"
  }
}
