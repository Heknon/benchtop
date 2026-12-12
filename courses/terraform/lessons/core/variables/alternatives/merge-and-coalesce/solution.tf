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
    tier    = optional(string)
  }))
}

locals {
  by_name = merge([for t in var.teams : { (t.name) = { size = length(t.members), tier = coalesce(t.tier, "standard") } }]...)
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
