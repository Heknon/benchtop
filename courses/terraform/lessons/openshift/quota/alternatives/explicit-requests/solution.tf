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
resource "kubernetes_namespace_v1" "search" {
  metadata {
    name = "${var.ws}-search"
  }
}

# The platform team's rule: every project gets a quota.
resource "kubernetes_resource_quota_v1" "search" {
  metadata {
    name      = "compute"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
  spec {
    hard = {
      "requests.cpu"    = "500m"
      "requests.memory" = "512Mi"
      "limits.cpu"      = "1"
      "limits.memory"   = "1Gi"
    }
  }
}

# Defaults for containers that don't say what they need, so the quota can
# account for them. Three replicas at 100m / 128Mi fit in 500m / 512Mi.
resource "kubernetes_limit_range_v1" "defaults" {
  metadata {
    name      = "defaults"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
  spec {
    limit {
      type = "Container"
      default_request = {
        cpu    = "100m"
        memory = "128Mi"
      }
      default = {
        cpu    = "250m"
        memory = "256Mi"
      }
    }
  }
}

resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
  spec {
    replicas = 3
    selector {
      match_labels = { app = "web" }
    }
    template {
      metadata {
        labels = { app = "web" }
      }
      spec {
        container {
          name  = "httpd"
          image = "localhost/kestrel/web:1.0"
          port {
            container_port = 8080
          }
          resources {
            requests = { cpu = "150m", memory = "160Mi" }
            limits   = { cpu = "300m", memory = "320Mi" }
          }
        }
      }
    }
  }
  timeouts {
    create = "60s"
    update = "60s"
  }
  depends_on = [kubernetes_resource_quota_v1.search, kubernetes_limit_range_v1.defaults]
}
