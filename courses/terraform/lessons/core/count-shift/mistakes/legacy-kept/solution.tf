terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

variable "teams" {
  type    = set(string)
  default = ["shop", "legacy", "payments"]
}

# Each team gets a generated database password. Replacing it locks the team out.
resource "random_password" "db" {
  for_each = var.teams
  length   = 20
  special  = false
}

resource "local_file" "credentials" {
  for_each        = var.teams
  filename        = "${path.module}/out/${each.key}.env"
  content         = "DB_PASSWORD=${random_password.db[each.key].result}\n"
  file_permission = "0600"
}

# Keyed by name now; tell Terraform which old index became which key.
moved {
  from = random_password.db[0]
  to   = random_password.db["shop"]
}
moved {
  from = random_password.db[2]
  to   = random_password.db["payments"]
}
moved {
  from = local_file.credentials[0]
  to   = local_file.credentials["shop"]
}
moved {
  from = local_file.credentials[2]
  to   = local_file.credentials["payments"]
}
moved {
  from = random_password.db[1]
  to   = random_password.db["legacy"]
}
moved {
  from = local_file.credentials[1]
  to   = local_file.credentials["legacy"]
}
