# A separate root configuration, with its own state, for the cluster's
# CustomResourceDefinitions. The Run button applies this one first.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {}

locals {
  group = "${var.ws}.lab.example"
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
