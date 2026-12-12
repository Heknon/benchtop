# modules/app: the shop, as one reusable module. Both environments call it.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

# TODO: this was copied from staging. Make the environment, replica count
# and image tag inputs, so envs/prod can call the same module.

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-staging-shop"
  }
}

resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    replicas = 1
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
          image = "localhost/kestrel/web:2.0"
        }
      }
    }
  }
}

output "namespace" {
  value = kubernetes_namespace_v1.shop.metadata[0].name
}
