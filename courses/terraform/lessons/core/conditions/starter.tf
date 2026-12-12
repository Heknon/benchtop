terraform {
  required_providers {
    local = { source = "hashicorp/local", version = "~> 2.9" }
  }
}

variable "env" {
  type    = string
  default = "dev"
  # TODO: only "dev", "staging" and "prod" are valid.
}

variable "replicas" {
  type    = number
  default = 1
  # TODO: between 1 and 10.
}

resource "local_file" "deploy" {
  filename = "${path.module}/out/deploy-${var.env}.conf"
  content  = "env=${var.env}\nreplicas=${var.replicas}\n"

  # TODO: production needs at least 2 replicas. Stop the plan otherwise.
}
