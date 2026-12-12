terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

module "team" {
  source   = "./modules/team"
  for_each = toset(["shop", "payments"])

  name = each.key
  dir  = "${path.module}/out"
}

output "env_files" {
  value = { for k, m in module.team : k => m.env_file }
}

