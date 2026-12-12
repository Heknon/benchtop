# modules/project v1.2.0: the baseline every kestrel project gets.

variable "namespace" {
  type = string
}

resource "kubernetes_resource_quota_v1" "compute" {
  metadata {
    name      = "compute"
    namespace = var.namespace
  }
  spec {
    hard = {
      "requests.cpu"    = "2"
      "requests.memory" = "2Gi"
    }
  }
}

resource "kubernetes_limit_range_v1" "defaults" {
  metadata {
    name      = "defaults"
    namespace = var.namespace
  }
  spec {
    limit {
      type            = "Container"
      default_request = { cpu = "50m", memory = "64Mi" }
      default         = { cpu = "250m", memory = "256Mi" }
    }
  }
}

output "namespace" {
  value = var.namespace
}
