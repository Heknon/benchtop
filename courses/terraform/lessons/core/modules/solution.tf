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

moved {
  from = random_password.shop_db
  to   = module.team["shop"].random_password.db
}
moved {
  from = local_file.shop_env
  to   = module.team["shop"].local_file.env
}
moved {
  from = random_password.payments_db
  to   = module.team["payments"].random_password.db
}
moved {
  from = local_file.payments_env
  to   = module.team["payments"].local_file.env
}
