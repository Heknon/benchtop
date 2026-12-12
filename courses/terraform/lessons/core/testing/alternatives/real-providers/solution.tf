# Real providers: apply writes out/ in a scratch copy, and the test destroys it after.

variables {
  name = "shop"
  dir  = "out"
}

run "file_is_named_after_the_team" {
  command = apply

  assert {
    condition     = local_file.env.filename == "out/shop.env"
    error_message = "Expected out/shop.env, got ${local_file.env.filename}."
  }
}

run "password_is_long_enough" {
  command = apply

  assert {
    condition     = length(random_password.db.result) >= 20
    error_message = "Passwords must be at least 20 characters."
  }
}

run "first_line_names_the_team" {
  command = apply

  assert {
    condition     = startswith(local_file.env.content, "TEAM=shop\n")
    error_message = "The env file must start with TEAM=shop."
  }
}

run "another_team" {
  command = apply

  variables {
    name = "payments"
  }

  assert {
    condition     = output.env_file == "out/payments.env"
    error_message = "The output should follow the team name."
  }
}
