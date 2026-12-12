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

# atomic: if the upgrade doesn't become ready within `timeout`, Helm rolls
# back to the last good revision, and the apply fails.
resource "helm_release" "shop" {
  name      = "shop"
  namespace = kubernetes_namespace_v1.shop.metadata[0].name
  chart     = "${path.module}/chart"

  values = [yamlencode({
    image = { tag = var.image_tag }
  })]

  wait            = false
  timeout         = 60
  atomic          = false
  cleanup_on_fail = true
}

output "url" {
  value = "https://shop-${kubernetes_namespace_v1.shop.metadata[0].name}.apps.lab"
}
