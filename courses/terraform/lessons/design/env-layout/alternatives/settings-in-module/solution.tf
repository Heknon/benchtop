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

# Each environment's settings live next to the code they configure.
locals {
  settings = {
    staging = { replicas = 1, image_tag = "2.0" }
    prod    = { replicas = 3, image_tag = "1.1" }
  }
  this = local.settings[var.env]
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
    replicas = local.this.replicas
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
          image = "localhost/kestrel/web:${local.this.image_tag}"
        }
      }
    }
  }
}

output "namespace" {
  value = kubernetes_namespace_v1.shop.metadata[0].name
}
