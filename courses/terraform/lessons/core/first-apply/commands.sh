# Reference console commands, run after the solution files are in place.
terraform init -input=false
terraform plan -out=tfplan
terraform show tfplan
terraform apply tfplan
