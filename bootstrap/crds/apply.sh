#!/usr/bin/env bash
set -euo pipefail

# Prometheus CRDs are chart templates, so Helm requires its ownership metadata
# when the Flux release takes over CRDs installed during bootstrap.
cd "$(dirname "$0")"
helmfile template -q | yq ea '
  select(.kind == "CustomResourceDefinition") |
  (select(.spec.group == "monitoring.coreos.com") | .metadata.labels."app.kubernetes.io/managed-by") = "Helm" |
  (select(.spec.group == "monitoring.coreos.com") | .metadata.annotations."meta.helm.sh/release-name") = "prometheus-operator-crds" |
  (select(.spec.group == "monitoring.coreos.com") | .metadata.annotations."meta.helm.sh/release-namespace") = "observability"
' - | kubectl apply --server-side --force-conflicts -f -
