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

resource "kubernetes_config_map_v1" "synonyms" {
  metadata {
    name      = "synonyms"
    namespace = kubernetes_namespace_v1.search.metadata[0].name
  }
  data = {
    "sofa" = "couch,settee"
    "tv"   = "television"
  }
}

import {
  to = kubernetes_namespace_v1.search
  id = "${var.ws}-search"
}

import {
  to = kubernetes_config_map_v1.settings
  id = "${var.ws}-search/settings"
}

import {
  to = kubernetes_service_account_v1.indexer
  id = "${var.ws}-search/indexer"
}

import {
  to = kubernetes_config_map_v1.synonyms
  id = "${var.ws}-search/synonyms"
}
