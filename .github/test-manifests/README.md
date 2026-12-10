# h8ber-mate test manifests

Throwaway Kubernetes resources used to exercise h8ber-mate schedules end to end:

- `namespace.yaml`: namespace `h8ber-test`, labeled `h8ber-mate/enabled=true` so
  h8ber-mate accepts schedules there.
- `frontend.yaml`, `backend.yaml`, `database.yaml`: light nginx deployments
  (2 replicas each) to have something to scale down/up.

## Usage

```bash
# Deploy
kubectl apply -k .github/test-manifests/

# Check
kubectl -n h8ber-test get deployments

# Clean up
kubectl delete -k .github/test-manifests/
```
