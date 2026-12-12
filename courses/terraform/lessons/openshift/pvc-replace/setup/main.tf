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

variable "claim_name" {
  type    = string
  default = "orders"
}

resource "kubernetes_namespace_v1" "orders" {
  metadata {
    name = "${var.ws}-orders"
  }
}

resource "kubernetes_persistent_volume_claim_v1" "orders" {
  metadata {
    name      = var.claim_name
    namespace = kubernetes_namespace_v1.orders.metadata[0].name
  }
  spec {
    access_modes = ["ReadWriteOnce"]
    resources {
      requests = { storage = "1Gi" }
    }
  }
  # The lab's storage binds a volume when the first pod uses the claim.
  wait_until_bound = false
}
