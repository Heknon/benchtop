# modules/app: the shop, as one reusable module. Both environments call it.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

variable "env" {
  type        = string
  description = "Environment name: part of the namespace."
  validation {
    condition     = contains(["staging", "prod"], var.env)
    error_message = "env is staging or prod."
  }
}

variable "replicas" {
  type = number
}

variable "image_tag" {
  type = string
}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-${var.env}-shop"
  }
}

resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    replicas = var.replicas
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
          image = "localhost/kestrel/web:${var.image_tag}"
        }
      }
    }
  }
}

output "namespace" {
  value = kubernetes_namespace_v1.shop.metadata[0].name
}
