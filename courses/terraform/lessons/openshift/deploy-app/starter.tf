terraform {
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.6"
    }
  }
}

# Reads the kubeconfig the lab gives this workspace (KUBE_CONFIG_PATH).
provider "kubernetes" {
  # OpenShift writes these on every namespace (lesson: The plan that never goes clean).
  ignore_annotations = [
    "^openshift\\.io/sa\\.scc\\.",
    "^security\\.openshift\\.io/",
  ]
}

variable "ws" {
  description = "Your workspace id; every namespace you create starts with it."
  type        = string
}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

resource "kubernetes_config_map_v1" "site" {
  metadata {
    name      = "site"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    "index.html" = "<h1>Kestrel shop</h1>\n"
  }
}

resource "kubernetes_deployment_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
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
          image = "localhost/kestrel/web:1.0"
          port {
            container_port = 8080
          }
          volume_mount {
            name       = "site"
            mount_path = "/var/www/html"
          }
        }
        volume {
          name = "site"
          config_map {
            name = kubernetes_config_map_v1.site.metadata[0].name
          }
        }
      }
    }
  }
}

# TODO: a Service named "web" that selects app=web, port 80 -> targetPort 8080.

# TODO: a Route named "web" (kubernetes_manifest, route.openshift.io/v1) to the
# Service, with edge TLS termination. Leave spec.host out: OpenShift assigns
# web-<namespace>.apps.lab.
