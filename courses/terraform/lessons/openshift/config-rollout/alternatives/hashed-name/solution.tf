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

# The data's hash in the ConfigMap's name: new data is a new ConfigMap, and
# the pod template refers to it by name, so the Deployment rolls.
resource "kubernetes_config_map_v1" "site" {
  metadata {
    name      = "site-${substr(sha256(var.motd), 0, 8)}"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  data = {
    "motd.txt" = "${var.motd}\n"
  }
  lifecycle {
    create_before_destroy = true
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
