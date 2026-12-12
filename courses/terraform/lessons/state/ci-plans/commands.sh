terraform plan -input=false -detailed-exitcode -out=ci.tfplan
terraform apply -auto-approve -input=false -target=kubernetes_config_map_v1.flags
terraform apply -input=false ci.tfplan || true
terraform plan -input=false -out=ci.tfplan
terraform apply -input=false ci.tfplan
