# Credentials come from KUBE_CONFIG_PATH (the CI bot's ServiceAccount).
provider "kubernetes" {
  # OpenShift writes these on every namespace; they aren't ours.
  ignore_annotations = ["^openshift\\.io/sa\\.scc\\.", "^security\\.openshift\\.io/"]
}
