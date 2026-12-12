terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

module "team" {
  source   = "./modules/team"
  count    = 2

  name = ["shop", "payments"][count.index]
  dir  = "${path.module}/out"
}

output "env_files" {
  value = { for i, m in module.team : ["shop", "payments"][i] => m.env_file }
}

moved {
  from = random_password.shop_db
  to   = module.team[0].random_password.db
}
moved {
  from = local_file.shop_env
  to   = module.team[0].local_file.env
}
moved {
  from = random_password.payments_db
  to   = module.team[1].random_password.db
}
moved {
  from = local_file.payments_env
  to   = module.team[1].local_file.env
}
