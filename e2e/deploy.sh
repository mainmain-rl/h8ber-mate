#!/usr/bin/env bash
# Deploy h8ber-mate and a demo workload into the current kubectl context (a kind cluster in CI).
#
# Usage: e2e/deploy.sh <image> [kind-cluster-name]
#   <image>              h8ber-mate image already present in the local Docker daemon
#   [kind-cluster-name]  when set, <image> is side-loaded into this kind cluster
set -euo pipefail

IMAGE="${1:?usage: $0 <image> [kind-cluster-name]}"
KIND_CLUSTER="${2:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

E2E_NAMESPACE="${E2E_NAMESPACE:-e2e-apps}"
E2E_DEPLOYMENT="${E2E_DEPLOYMENT:-demo}"
WORKLOAD_IMAGE="busybox:1.37"

if [[ -n "$KIND_CLUSTER" ]]; then
  # Only the locally built image is side-loaded. Third-party images (postgres, busybox) are
  # pulled by the node itself: `kind load` cannot import multi-arch images from Docker's
  # containerd image store.
  kind load docker-image --name "$KIND_CLUSTER" "$IMAGE"
fi

echo "::group::Deploy h8ber-mate ($IMAGE)"
# The manifest ships no Secret: create one with the credentials the tests log in with.
# The PostgreSQL password is fixed: the database keeps the one from the first run.
kubectl create namespace h8ber-mate --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret generic h8ber-mate-secrets -n h8ber-mate --dry-run=client -o yaml \
  --from-literal=POSTGRES_USER=h8ber-mate \
  --from-literal=POSTGRES_DB=h8ber-mate \
  --from-literal=POSTGRES_PASSWORD=e2e-postgres-password \
  --from-literal=ADMIN_EMAIL=admin@example.com \
  --from-literal=ADMIN_PASSWORD="${E2E_ADMIN_PASSWORD:-ChangeThisAdminPassword123!}" \
  --from-literal=JWT_SECRET_KEY="$(openssl rand -hex 32)" | kubectl apply -f -
sed -e "s#image: ghcr.io/mainmain-rl/h8ber-mate:.*#image: ${IMAGE}#" \
    -e "s#imagePullPolicy: Always#imagePullPolicy: IfNotPresent#" \
    "$ROOT/k8s/all-in-one.yaml" | kubectl apply -f -
kubectl -n h8ber-mate rollout status statefulset/postgres --timeout=180s
kubectl -n h8ber-mate rollout status deployment/h8ber-mate --timeout=240s
echo "::endgroup::"

echo "::group::Deploy demo workload ${E2E_NAMESPACE}/${E2E_DEPLOYMENT}"
kubectl apply -f - <<EOF
apiVersion: v1
kind: Namespace
metadata:
  name: ${E2E_NAMESPACE}
  labels:
    h8ber-mate/enabled: "true"
---
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ${E2E_DEPLOYMENT}
  namespace: ${E2E_NAMESPACE}
spec:
  replicas: 2
  selector:
    matchLabels:
      app: ${E2E_DEPLOYMENT}
  template:
    metadata:
      labels:
        app: ${E2E_DEPLOYMENT}
    spec:
      terminationGracePeriodSeconds: 0
      containers:
        - name: sleeper
          image: ${WORKLOAD_IMAGE}
          imagePullPolicy: IfNotPresent
          command: ["sh", "-c", "trap 'exit 0' TERM; sleep infinity & wait"]
          resources:
            requests:
              cpu: 10m
              memory: 8Mi
EOF
kubectl -n "${E2E_NAMESPACE}" rollout status "deployment/${E2E_DEPLOYMENT}" --timeout=120s
echo "::endgroup::"
