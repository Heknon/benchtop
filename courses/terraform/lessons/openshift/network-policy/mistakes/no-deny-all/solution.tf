terraform {
  required_providers {
    kubernetes = {
      source  = "hashicorp/kubernetes"
      version = "~> 3.6"
    }
  }
}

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

resource "kubernetes_service_v1" "web" {
  metadata {
    name      = "web"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    selector = { app = "web" }
    port {
      name        = "http"
      port        = 80
      target_port = 8080
    }
  }
}

# The batch jobs live next door. They have no business calling the shop.
resource "kubernetes_namespace_v1" "batch" {
  metadata {
    name = "${var.ws}-batch"
  }
}

# Security hardening ticket SEC-212: "every project denies ingress by
# default; allow only what's needed." The Route must keep working.
resource "kubernetes_network_policy_v1" "deny_all" {
  count = 0
  metadata {
    name      = "deny-all"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    pod_selector {}
    policy_types = ["Ingress"]
  }
}

# The router's pods run in openshift-ingress, which carries this label.
resource "kubernetes_network_policy_v1" "from_router" {
  metadata {
    name      = "allow-from-router"
    namespace = kubernetes_namespace_v1.shop.metadata[0].name
  }
  spec {
    pod_selector {
      match_labels = { app = "web" }
    }
    policy_types = ["Ingress"]
    ingress {
      from {
        namespace_selector {
          match_labels = { "policy-group.network.openshift.io/ingress" = "" }
        }
      }
      ports {
        port     = "8080"
        protocol = "TCP"
      }
    }
  }
}

resource "kubernetes_manifest" "route" {
  manifest = {
    apiVersion = "route.openshift.io/v1"
    kind       = "Route"
    metadata = {
      name      = "web"
      namespace = kubernetes_namespace_v1.shop.metadata[0].name
    }
    spec = {
      to   = { kind = "Service", name = kubernetes_service_v1.web.metadata[0].name }
      port = { targetPort = "http" }
      tls = {
        termination                   = "edge"
        insecureEdgeTerminationPolicy = "Redirect"
      }
    }
  }
}

output "url" {
  value = "https://web-${kubernetes_namespace_v1.shop.metadata[0].name}.apps.lab"
}
