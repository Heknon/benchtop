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

# Ticket STOR-88: "Rename the orders claim to orders-data (naming
# standard), and label it for the nightly backup: kestrel.io/backup=daily."
# The orders database lives on this volume.
# TODO: do what can be done safely, and make sure no apply can ever
# delete this claim by accident.
variable "claim_name" {
  type    = string
  default = "orders-data"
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
    labels    = { "kestrel.io/backup" = "daily" }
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
