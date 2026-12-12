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

# TODO: a release with a broken image applies green, and nobody notices
# until users do. Make a bad release fail the apply, and a good one pass.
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
        }
      }
    }
  }
}
