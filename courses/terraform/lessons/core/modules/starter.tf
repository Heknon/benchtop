terraform {
  required_providers {
    local  = { source = "hashicorp/local", version = "~> 2.9" }
    random = { source = "hashicorp/random", version = "~> 3.9" }
  }
}

# TODO: the same two resources, copied per team. A third team is coming:
# move this into modules/team and call it once per team.

# --- shop ---------------------------------------------------------------
resource "random_password" "shop_db" {
  length  = 20
  special = false
}

resource "local_file" "shop_env" {
  filename        = "${path.module}/out/shop.env"
  content         = "TEAM=shop\nDB_PASSWORD=${random_password.shop_db.result}\n"
  file_permission = "0600"
}

# --- payments -------------------------------------------------------------
resource "random_password" "payments_db" {
  length  = 20
  special = false
}

resource "local_file" "payments_env" {
  filename        = "${path.module}/out/payments.env"
  content         = "TEAM=payments\nDB_PASSWORD=${random_password.payments_db.result}\n"
  file_permission = "0600"
}
