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

# TODO: three replicas never become available. Find out why, and make them
# fit the quota. (A LimitRange gives every container defaults.)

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
        }
      }
    }
  }
  timeouts {
    create = "60s"
    update = "60s"
  }
  depends_on = [kubernetes_resource_quota_v1.search]
}
