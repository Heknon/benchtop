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

resource "kubernetes_namespace_v1" "analytics" {
  metadata {
    name = "${var.ws}-analytics"
  }
}

resource "kubernetes_config_map_v1" "dashboards" {
  metadata {
    name      = "dashboards"
    namespace = kubernetes_namespace_v1.analytics.metadata[0].name
  }
  data = {
    revenue = "v2"
  }
}
