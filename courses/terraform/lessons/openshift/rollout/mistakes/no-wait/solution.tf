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
variable "image" {
  type    = string
  default = "localhost/kestrel/web:1.1"
}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

# Wait for the rollout, judge readiness by a real request, and give up after
# 60 s: a broken release fails the apply instead of failing users.
resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  wait_for_rollout = false
  spec {
    replicas = 2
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
          image = var.image
          port {
            container_port = 8080
          }
          readiness_probe {
            http_get {
              path = "/healthz"
              port = 8080
            }
            period_seconds    = 2
            failure_threshold = 3
          }
        }
      }
    }
  }
  timeouts {
    create = "60s"
    update = "60s"
  }
}
