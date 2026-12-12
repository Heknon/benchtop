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

# Production: copied from the module.
locals {
  env       = "prod"
  replicas  = 3
  image_tag = "1.1"
}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-${local.env}-shop"
  }
}

resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    replicas = local.replicas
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
          image = "localhost/kestrel/web:${local.image_tag}"
        }
      }
    }
  }
}

