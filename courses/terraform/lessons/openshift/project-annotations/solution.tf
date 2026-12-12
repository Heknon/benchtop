terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {
  # OpenShift writes these on every namespace (SCC ranges, pod security level).
  # They are the cluster's, not ours: don't plan to remove them.
  ignore_annotations = [
    "^openshift\\.io/sa\\.scc\\.",
    "^security\\.openshift\\.io/",
  ]
}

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
