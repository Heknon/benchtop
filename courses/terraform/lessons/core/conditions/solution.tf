terraform {
  required_providers {
    local = { source = "hashicorp/local", version = "~> 2.9" }
  }
}

variable "env" {
  type    = string
  default = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.env)
    error_message = "env must be one of dev, staging or prod."
  }
}

variable "replicas" {
  type    = number
  default = 1

  validation {
    condition     = var.replicas >= 1 && var.replicas <= 10
    error_message = "replicas must be between 1 and 10."
  }
}

resource "local_file" "deploy" {
  filename = "${path.module}/out/deploy-${var.env}.conf"
  content  = "env=${var.env}\nreplicas=${var.replicas}\n"

  lifecycle {
    precondition {
      condition     = var.env != "prod" || var.replicas >= 2
      error_message = "prod needs at least 2 replicas, got ${var.replicas}."
    }
    postcondition {
      condition     = endswith(self.content, "replicas=${var.replicas}\n")
      error_message = "The deploy file doesn't record the replica count."
    }
  }
}

check "replicas_odd_in_prod" {
  assert {
    condition     = var.env != "prod" || var.replicas % 2 == 1
    error_message = "An even replica count in prod can split a quorum; consider ${var.replicas + 1}."
  }
}
