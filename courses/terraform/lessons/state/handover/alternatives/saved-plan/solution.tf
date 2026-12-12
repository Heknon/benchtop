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

# Handed over to the data team (their repo imports these): forget, don't destroy.
removed {
  from = kubernetes_config_map_v1.dashboards
  lifecycle {
    destroy = false
  }
}

removed {
  from = kubernetes_namespace_v1.analytics
  lifecycle {
    destroy = false
  }
}
