#!/usr/bin/env bash
# Brings up the whole platform locally: kind cluster -> Argo CD -> root app.
# Argo CD then installs cert-manager, Argo Rollouts, Prometheus/Alertmanager,
# the remediator and every service under services/ from this repository.
# Needs: docker, kind, kubectl.
set -euo pipefail
cd "$(dirname "$0")/.."
CLUSTER=paved-path
ARGOCD_VERSION=v2.13.2

if ! kind get clusters | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER"
fi

echo "==> building and loading images"
docker build -q -t demo-api:1.0.0 services/demo-api
docker build -q -t platform-tools:dev tools
kind load docker-image demo-api:1.0.0 platform-tools:dev --name "$CLUSTER"

echo "==> installing Argo CD $ARGOCD_VERSION"
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n argocd --server-side -f "https://raw.githubusercontent.com/argoproj/argo-cd/$ARGOCD_VERSION/manifests/install.yaml"
kubectl -n argocd rollout status deploy/argocd-server --timeout=300s

echo "==> bootstrapping GitOps (app of apps)"
kubectl apply -f gitops/bootstrap/root-app.yaml

cat <<MSG

Platform is syncing. Watch it with:
  kubectl -n argocd get applications -w
Argo CD UI:  kubectl -n argocd port-forward svc/argocd-server 8080:443
  user: admin  password: kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d
MSG
