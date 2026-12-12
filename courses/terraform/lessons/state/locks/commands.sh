oc get lease lock-tfstate-default-shop -n $WS-state -o yaml
terraform force-unlock -force "$(oc get lease lock-tfstate-default-shop -n $WS-state -o jsonpath='{.spec.holderIdentity}')"
terraform apply -auto-approve -input=false
