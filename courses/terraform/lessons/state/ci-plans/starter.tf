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

# This pull request changes both ConfigMaps. Work through it as CI would:
#   1. CI saves a plan for review, and needs to know whether it has changes.
#   2. While the PR waits for review, an urgent hotfix ships only `flags`.
#   3. CI then applies the reviewed plan. What happens?
#   4. Get the cluster to match this code.
# TODO: do these steps in the console.
resource "kubernetes_config_map_v1" "flags" {
  metadata {
    name      = "flags"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    new_checkout = "true"
  }
}

resource "kubernetes_config_map_v1" "prices" {
  metadata {
    name      = "prices"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    currency = "USD"
  }
}
