# Troubleshooting h8ber-mate

## Schedule not triggering

```bash
# Check the scheduler is running
kubectl logs -n h8ber-mate -l app=h8ber-mate -f | grep "Scheduler started"

# Check the schedule exists and is enabled
curl http://localhost:8000/api/schedules -H "Authorization: Bearer YOUR_TOKEN"

# Check the timezone
kubectl get deployment -n h8ber-mate h8ber-mate -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="TIMEZONE")].value}'
```

If `TIMEZONE` is not set, schedules run in `Europe/Paris`.

## Permission denied

```bash
kubectl auth can-i get deployments --as=system:serviceaccount:h8ber-mate:h8ber-mate -n my-namespace
kubectl auth can-i patch deployments --as=system:serviceaccount:h8ber-mate:h8ber-mate -n my-namespace
```

## Namespace not in the dropdown

```bash
# Check the label exists
kubectl get namespace my-namespace -o jsonpath='{.metadata.labels.h8ber-mate/enabled}'
# Should output: true

# Add it if missing
kubectl label namespace my-namespace h8ber-mate/enabled=true
```

## Debugging the container

The image is [distroless](https://github.com/GoogleContainerTools/distroless): it has no shell, so `kubectl exec ... -- sh` does not work. Attach an ephemeral debug container that shares the pod's process namespace instead:

```bash
POD=$(kubectl get pod -n h8ber-mate -l app=h8ber-mate -o name | head -n 1)
kubectl debug -n h8ber-mate -it "$POD" --image=busybox:1.37 --target=h8ber-mate
```

## Reset the database (⚠️ deletes all schedules)

Drop and recreate the PostgreSQL database while the app is stopped. On startup the app recreates its tables and the admin user from `ADMIN_EMAIL` / `ADMIN_PASSWORD`:

```bash
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=0
kubectl -n h8ber-mate exec postgres-0 -- sh -c 'dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=1
```

Deleting the PersistentVolumeClaim does not erase the data: the PersistentVolume uses `persistentVolumeReclaimPolicy: Retain` and a `hostPath` on the node (`/mnt/data/postgres`).
