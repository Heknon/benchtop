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
# The state file for this configuration was deleted (a laptop wiped, no
# remote backend). Everything below still exists in the cluster, plus a
# ConfigMap "synonyms" that someone created by hand and nobody wrote down.
#
# TODO: adopt every object into state without recreating anything, and
# bring "synonyms" under management too.
resource "kubernetes_namespace_v1" "search" {
  metadata {
    name = "${var.ws}-search"
  }
}

resource "kubernetes_config_map_v1" "settings" {
  metadata {
    name      = "settings"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
  data = {
    index   = "products-v3"
    shards  = "3"
  }
}

resource "kubernetes_service_account_v1" "indexer" {
  metadata {
    name      = "indexer"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
}
