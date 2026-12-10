---
name: h8ber-test-deploy
description: Use when the user asks to test h8ber-mate (a new version/branch/PR) against a real Kubernetes cluster, or asks to apply the throwaway "bullshit" test manifests (frontend/backend/database deployments in the h8ber-test namespace) to exercise hibernation schedules end to end.
---

# Test h8ber-mate with throwaway manifests

Deploy h8ber-mate against a real cluster using disposable nginx workloads, so
schedules (scale down/up) can be verified without touching production
namespaces.

## Where the test manifests live

Repo `mainmain-rl/h8ber-mate`, directory `.github/test-manifests/`:

- `namespace.yaml` — namespace `h8ber-test`, labeled `h8ber-mate/enabled=true`
  (the label h8ber-mate requires to accept schedules in a namespace).
- `frontend.yaml`, `backend.yaml`, `database.yaml` — three nginx:stable-alpine
  deployments, 2 replicas each, with tiny resource requests.
- `kustomization.yaml` — applies all four in order.

## Hard rules

1. NEVER schedule or scale anything outside the `h8ber-test` namespace. Confirm
   the kubectl context (`kubectl config current-context`) before applying.
2. The `h8ber-mate/enabled=true` namespace label is mandatory; schedules are
   rejected (403) without it.
3. Clean up after testing unless the user asks to keep the fixtures.

## Workflow

1. Confirm the target context and that no `h8ber-test` namespace exists yet:
   `kubectl config current-context && kubectl get namespace h8ber-test`.
2. Apply the fixtures: `kubectl apply -k .github/test-manifests/`
   (from the repo root). Verify: `kubectl -n h8ber-test get deploy,pods -w`.
3. Run the h8ber-mate version under test:
   - Local backend: from the repo, run the backend (FastAPI/uv) with the
     kubeconfig of the target cluster; it defaults to SQLite.
   - Or deploy the app itself: `kubectl apply -f k8s/all-in-one.yaml` on the
     branch under test.
   - Default admin credentials come from settings (admin@h8ber-mate.local /
     admin unless overridden).
4. Create schedules through the UI or API (POST /schedules) for the
   `frontend`, `backend`, and/or `database` deployments. To test multiple
   schedules per deployment (PR #4 feature), create two overlapping windows on
   the same deployment, e.g. 22:00→08:00 and 13:00→14:00.
5. Verify behavior: watch replicas drop to 0 during a hibernation window and
   return to 2 when no window is active:
   `watch kubectl -n h8ber-test get deploy` or
   `kubectl -n h8ber-test get deploy -w`.
   For quick checks, create a schedule whose window covers "now" — creation
   scales the deployment down immediately.
6. Clean up when done: `kubectl delete -k .github/test-manifests/` and remove
   any schedules created during the test.

## Gotchas

- Timezone matters: schedule windows are evaluated in the app's configured
  TIMEZONE setting, not the browser's.
- A deployment scales down if ANY enabled schedule is in its hibernation window;
  it scales back up only when NO enabled schedule is in one.
- The one-schedule-per-deployment unique constraint (PR #4) is dropped by a
  runtime migration at app startup; nothing manual is required.
