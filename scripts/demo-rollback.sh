#!/usr/bin/env bash
# Canary rollback demo in a sandbox namespace (outside GitOps so it can be
# changed freely): deploys demo-api v1, then ships a "v2" that fails 60% of
# requests. The error-rate analysis fails and Argo Rollouts aborts the canary,
# leaving v1 serving all traffic. Run after `make up` has finished syncing.
set -euo pipefail
cd "$(dirname "$0")/.."
NS=canary-demo

docker build -q -t demo-api:2.0.0 services/demo-api
kind load docker-image demo-api:2.0.0 --name paved-path

helm upgrade --install demo charts/service -n "$NS" --create-namespace \
  -f services/demo-api/values.yaml --set rollout.pauseSeconds=90 --wait
kubectl -n "$NS" run load --image=curlimages/curl --restart=Never -- \
  sh -c 'while true; do curl -s -o /dev/null http://demo/; sleep 0.1; done' || true

echo "==> shipping a bad release (60% errors)"
helm upgrade demo charts/service -n "$NS" -f services/demo-api/values.yaml \
  --set image.tag=2.0.0 --set env.ERROR_RATE=0.6 --set rollout.pauseSeconds=90

echo "==> watching: expect AnalysisRun Failed -> rollout Degraded (aborted), stable stays on 1.0.0"
for _ in $(seq 1 60); do
  phase=$(kubectl -n "$NS" get rollout demo -o jsonpath='{.status.phase}')
  echo "$(date +%T) phase=$phase"
  [ "$phase" = "Degraded" ] && break
  sleep 10
done
kubectl -n "$NS" get analysisrun
