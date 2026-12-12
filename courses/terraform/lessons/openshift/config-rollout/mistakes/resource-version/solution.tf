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
variable "motd" {
  type    = string
  default = "Spring sale: free shipping"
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
    "motd.txt" = "${var.motd}\n"
  }
}

# A hash of the ConfigMap's data on the pod template: when the data changes,
# the template changes, and the Deployment rolls new pods that read it.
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
        annotations = {
          "kestrel.io/config-hash" = kubernetes_config_map_v1.site.metadata[0].resource_version
        }
      }
      spec {
        container {
          name  = "httpd"
          image = "localhost/kestrel/web:1.1"
          volume_mount {
            name       = "site"
            mount_path = "/var/www/html/motd.txt"
            sub_path   = "motd.txt"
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
  timeouts {
    create = "90s"
    update = "90s"
  }
}
