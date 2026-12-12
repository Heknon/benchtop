terraform {
  required_providers {
    kubernetes = { source = "hashicorp/kubernetes", version = "~> 3.6" }
    helm       = { source = "hashicorp/helm", version = "~> 3.0" }
  }
}

variable "ws" {
  type = string
}

variable "image_tag" {
  type    = string
  default = "1.1"
}

provider "kubernetes" {
  ignore_annotations = ["^openshift\\.io/sa\\.scc\\.", "^security\\.openshift\\.io/"]
}

# Like the kubernetes provider, helm reads KUBE_CONFIG_PATH.
provider "helm" {}

resource "kubernetes_namespace_v1" "shop" {
  metadata {
    name = "${var.ws}-shop"
  }
}

# Last release, someone shipped a tag that doesn't exist. The apply failed
# after a while, the release was left `failed`, and the next pipeline run
# had to be fixed by hand.
# TODO: make a failed upgrade undo itself, quickly.
resource "helm_release" "shop" {
  name      = "shop"
  namespace = kubernetes_namespace_v1.shop.metadata[0].name
  chart     = "${path.module}/chart"

  values = [yamlencode({
    image = { tag = var.image_tag }
  })]

  wait    = true
  timeout = 60
}

output "url" {
  value = "https://shop-${kubernetes_namespace_v1.shop.metadata[0].name}.apps.lab"
}
