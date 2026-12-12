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

resource "kubernetes_namespace_v1" "payments" {
  metadata {
    name   = "${var.ws}-payments"
    labels = { "kestrel.io/tier" = "gold" }
  }
}

resource "kubernetes_config_map_v1" "limits" {
  metadata {
    name      = "limits"
    namespace = kubernetes_namespace_v1.payments.metadata[0].name
  }
  data = {
    max_connections = "200"
    rate_limit_rps  = "50"
  }
}
