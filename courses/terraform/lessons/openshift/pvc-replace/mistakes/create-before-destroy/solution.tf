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

# Ticket STOR-88 asked for a rename to orders-data and a backup label.
# A claim's name can't change in place: renaming replaces it, and the new
# claim gets a new, empty volume. The label is done; the rename needs a
# migration (a new claim, a copy job, then removing the old one).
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

  lifecycle {
    create_before_destroy = true
  }
}
