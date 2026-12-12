terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {}

resource "kubernetes_namespace_v1" "payments" {
  metadata {
    name = "${var.ws}-payments"
    annotations = {
      "kestrel.io/team"  = "payments"
      "kestrel.io/owner" = "dee@kestrel.internal"
    }
    labels = {
      "kestrel.io/tier" = "gold"
    }
  }
}
