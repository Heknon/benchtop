# The CRD kept as YAML (as the operator ships it), templated with the group.
terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
  }
}

variable "ws" {
  type = string
}

provider "kubernetes" {}

resource "kubernetes_manifest" "crd" {
  manifest = yamldecode(templatefile("${path.module}/promotions.yaml.tftpl", { group = "${var.ws}.lab.example" }))
}
