# Tests for this module. `terraform test` runs every `run` block in order.
# Mock the providers so tests need no real files or randomness:
#   mock_provider "local" {}
#   mock_provider "random" {}
#
# TODO: set `variables`, then add runs that check
#   - the env file is named after the team, in `dir`
#   - the password is at least 20 characters
#   - the file's first line is TEAM=<name>
