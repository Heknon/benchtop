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

# Last night two things were changed by hand, outside Terraform:
#  - the on-call engineer raised max_connections to 200 to stop an outage
#    (keep it: the incident review agreed);
#  - someone relabelled the namespace "bronze" by mistake (put it back).
# TODO: find both changes, keep the first, revert the second.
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
    max_connections = "100"
    rate_limit_rps  = "50"
  }
}
