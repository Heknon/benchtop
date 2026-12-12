terraform {
  required_providers {
    local = { source = "hashicorp/local", version = "~> 2.9" }
  }
}

variable "env" {
  type        = string
  description = "Environment name, used as a prefix."
}

variable "teams" {
  type = list(object({
    name    = string
    members = list(string)
    tier    = optional(string, "standard")
  }))
}

locals {
  by_name = {
    payments = { size = 2, tier = "gold" }
    search   = { size = 1, tier = "standard" }
    shop     = { size = 3, tier = "standard" }
  }
}

resource "local_file" "teams" {
  filename = "${path.module}/out/teams.json"
  content  = jsonencode(local.by_name)
}

output "by_name" {
  value = local.by_name
}

output "prefix" {
  value = "${var.env}-kestrel"
}
