mock_provider "local" {}
mock_provider "random" {}

variables {
  name = "shop"
  dir  = "out"
}

run "file_is_named_after_the_team" {
  command = plan

  assert {
    condition     = local_file.env.filename == "out/shop.env"
    error_message = "Expected out/shop.env, got ${local_file.env.filename}."
  }
}

run "password_is_long_enough" {
  command = plan

  assert {
    condition     = random_password.db.length >= 20
    error_message = "Passwords must be at least 20 characters."
  }
}

run "first_line_names_the_team" {
  # The content includes the generated password, which isn't known until
  # apply. (This assertion would pass at plan too: Terraform tracks the known
  # prefix of an unknown string. One on the password itself would not.)
  # With mock providers, "apply" creates nothing real.
  command = apply

  assert {
    condition     = startswith(local_file.env.content, "TEAM=shop\n")
    error_message = "The env file must start with TEAM=shop."
  }
}

run "another_team" {
  command = plan

  variables {
    name = "payments"
  }

  assert {
    condition     = output.env_file == "out/payments.env"
    error_message = "The output should follow the team name."
  }
}
