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

locals {
  group = "${var.ws}.lab.example"
}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

# The promotions operator's CRD, and two promotions for the shop.
# TODO: `terraform plan` fails before anything is created. Split this so the
# CRD is applied first, by the configuration in crds/.
import {
  to = kubernetes_manifest.crd
  id = "apiVersion=apiextensions.k8s.io/v1,kind=CustomResourceDefinition,name=promotions.${local.group}"
}

resource "kubernetes_manifest" "crd" {
  manifest = {
    apiVersion = "apiextensions.k8s.io/v1"
    kind       = "CustomResourceDefinition"
    metadata   = { name = "promotions.${local.group}" }
    spec = {
      group = local.group
      scope = "Namespaced"
      names = { plural = "promotions", singular = "promotion", kind = "Promotion" }
      versions = [{
        name    = "v1"
        served  = true
        storage = true
        schema = {
          openAPIV3Schema = {
            type = "object"
            properties = {
              spec = {
                type = "object"
                properties = {
                  code     = { type = "string" }
                  discount = { type = "integer", minimum = 1, maximum = 90 }
                }
              }
            }
          }
        }
      }]
    }
  }
}

resource "kubernetes_manifest" "promotion" {
  for_each = { spring = 10, members = 15 }

  manifest = {
    apiVersion = "${local.group}/v1"
    kind       = "Promotion"
    metadata = {
      name      = each.key
      namespace = kubernetes_namespace_v1.shop.metadata[0].name
    }
    spec = {
      code     = upper(each.key)
      discount = each.value
    }
  }
}
