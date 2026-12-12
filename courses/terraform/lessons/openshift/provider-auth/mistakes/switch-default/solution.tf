terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type        = string
  description = "Your workspace id (set by the lab as TF_VAR_ws)."
}

# Your workspace's identity: may change namespaces named <ws>-*.
provider "kubernetes" {
  config_path    = "${path.module}/kube/config"
  config_context = "team"
}

# The deployer who owns namespace team-<ws>.
provider "kubernetes" {
  alias          = "team"
  config_path    = "${path.module}/kube/config"
  config_context = "team"
}

resource "kubernetes_namespace_v1" "web" {
  metadata {
    name = "${var.ws}-web"
  }
}

resource "kubernetes_config_map_v1" "settings" {
  metadata {
    name      = "settings"
    namespace = kubernetes_namespace_v1.web.metadata[0].name
  }
  data = {
    log_level = "info"
  }
}

# These two live in team-<ws>, which only the deployer may change.
resource "kubernetes_config_map_v1" "release" {
  provider = kubernetes.team

  metadata {
    name      = "release"
    namespace = "team-${var.ws}"
  }
  data = {
    version = "1.4.2"
  }
}

resource "kubernetes_manifest" "notes" {
  provider = kubernetes.team

  manifest = {
    apiVersion = "v1"
    kind       = "ConfigMap"
    metadata   = { name = "notes", namespace = "team-${var.ws}" }
    data       = { owner = "team", channel = "#kestrel-web" }
  }
}
