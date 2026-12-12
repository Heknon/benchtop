mock_provider "local" {}
mock_provider "random" {}

variables {
  name = "shop"
  dir  = "out"
}

run "everything" {
  command = apply

  assert {
    condition     = local_file.env.filename == "out/shop.env"
    error_message = "Wrong file name."
  }
  assert {
    condition     = random_password.db.length >= 20
    error_message = "Password too short."
  }
  assert {
    condition     = startswith(local_file.env.content, "TEAM=shop\n")
    error_message = "No TEAM line."
  }
}
