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
resource "kubernetes_namespace_v1" "reports" {
  metadata {
    name = "${var.ws}-reports"
  }
}

# The vendor's instructions say "runs as root". The httpd image is built to
# run as any user ID, so that's not true for this image.
# TODO: get two pods running without root, either by dropping the root
# requirement, or by running as uid 1001 with a ServiceAccount that may use
# the nonroot-v2 SCC.
resource "kubernetes_deployment_v1" "reports" {
  metadata {
    name      = "reports"
    namespace = kubernetes_namespace_v1.reports.metadata[0].name
  }
  spec {
    replicas = 2
    selector {
      match_labels = { app = "reports" }
    }
    template {
      metadata {
        labels = { app = "reports" }
      }
      spec {
        container {
          name  = "httpd"
          image = "localhost/kestrel/web:1.0"
          security_context {
            run_as_user = 0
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
