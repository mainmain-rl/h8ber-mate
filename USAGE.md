# Using h8ber-mate

## 1. Enable scheduling for a namespace

```bash
kubectl label namespace my-app h8ber-mate/enabled=true
```

Only labeled namespaces appear in the UI and accept schedules. If you remove the label, existing schedules stop turning deployments off; those already off are still turned back on at their scale-up time.

## 2. Create a schedule

**In the UI:**

1. Open h8ber-mate in your browser
2. Click **New Schedule**
3. Select a namespace (only labeled namespaces appear)
4. Select a deployment
5. Set the scale-down time (e.g. `22:00`)
6. Set the scale-up time (e.g. `08:00`)
7. Click **Create Schedule**

**With the API:**

```bash
# 1. Sign in to get a token
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email": "admin@h8ber-mate.local", "password": "YOUR_PASSWORD"}'

# 2. Create a schedule
curl -X POST http://localhost:8000/api/schedules \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "namespace": "my-app",
    "deployment_name": "my-deployment",
    "scale_down_time": "22:00",
    "scale_up_time": "08:00"
  }'
```

For scripts and automation, create an API key (`POST /api/api-keys`) and send it the same way, as `Authorization: Bearer YOUR_API_KEY`.

## 3. Multiple schedules per deployment

A deployment can have several schedules, for example night + lunch:

```bash
# Night schedule: 22:00 - 08:00
curl -X POST http://localhost:8000/api/schedules \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"namespace": "my-app", "deployment_name": "my-deployment", "scale_down_time": "22:00", "scale_up_time": "08:00"}'

# Lunch schedule: 13:00 - 14:00
curl -X POST http://localhost:8000/api/schedules \
  -H "Authorization: Bearer YOUR_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"namespace": "my-app", "deployment_name": "my-deployment", "scale_down_time": "13:00", "scale_up_time": "14:00"}'
```

The deployment scales down if **any** enabled schedule is active, and scales up only when **no** enabled schedule is active.

## 4. Monitor schedules

**Dashboard:** green = enabled, red = disabled, "Currently scaled down" = hibernated.

**API:**

```bash
curl http://localhost:8000/api/schedules -H "Authorization: Bearer YOUR_TOKEN"
```

## 5. Edit a schedule

- **UI:** click the edit icon (✏️)
- **API:** `PATCH /api/schedules/{id}`

Enabling and disabling act right away:

- Disabling a schedule while it hibernates the deployment scales it back up, unless another enabled schedule is active.
- Enabling a schedule during its hibernation window scales the deployment down immediately.

## 6. Delete a schedule

Deleting a schedule scales the deployment back up to its original replica count, unless another enabled schedule is active. If Kubernetes refuses the scale-up, the schedule is kept and the API answers 502: try again.

## How it works

1. **Schedule creation:** the current replica count is saved as the baseline.
2. **Periodic check:** APScheduler evaluates the schedules every minute, at HH:MM:00.
3. **Scale down:** at the scale-down time, the deployment goes to 0 replicas.
4. **Scale up:** at the scale-up time, the deployment goes back to its original replica count.
5. **State persistence:** all state is saved in the database and survives restarts.
6. **Timezone:** all times are read in the configured `TIMEZONE`.

With `FLUXCD_OPTION` or `ARGOCD_OPTION` enabled, a scaled-down deployment also gets the FluxCD (`kustomize.toolkit.fluxcd.io/reconcile: disabled`) annotation, so FluxCD does not scale it back up. With `ARGOCD_OPTION`, the ArgoCD Application that owns the deployment gets `argocd.argoproj.io/skip-reconcile: "true"`, so **the whole Application stops syncing** while any of its deployments is off (see [ArgoCD](INSTALLING.md#argocd)). Both are removed on scale-up.

### Example timeline

**Schedule:** scale down 22:00, scale up 08:00 (Europe/Paris)

```
07:00 ────► ✅ Running (3 replicas)
22:00 ────► 🌙 Scaled down to 0 (hibernation starts)
23:30 ────► 💤 Still hibernated (0 replicas)
08:00 ────► ☀️ Scaled up to 3 replicas
10:00 ────► ✅ Running normally (3 replicas)
```

## API reference

All endpoints are under `/api`. The full, interactive documentation is at `/api/docs` (Swagger UI) on a running instance.

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/login` | Sign in with email and password, get a JWT |
| `POST` | `/api/auth/refresh` | Get a new access token from a refresh token |
| `POST` | `/api/auth/logout` | Sign out |
| `POST` | `/api/auth/change-password` | Change your password |
| `GET` | `/api/schedules` | List schedules |
| `POST` | `/api/schedules` | Create a schedule |
| `GET` | `/api/schedules/{id}` | Get a schedule |
| `PATCH` | `/api/schedules/{id}` | Update a schedule |
| `DELETE` | `/api/schedules/{id}` | Delete a schedule |
| `GET` | `/api/namespaces` | List labeled namespaces |
| `GET` | `/api/namespaces/{namespace}/deployments` | List the deployments of a namespace |
| `GET` | `/api/users/me` | Get the signed-in user |
| `GET` | `/api/users` | List users (admin) |
| `POST` | `/api/users` | Create a user (admin) |
| `GET` | `/api/users/{id}` | Get a user (admin) |
| `PATCH` | `/api/users/{id}` | Update a user (admin) |
| `DELETE` | `/api/users/{id}` | Delete a user (admin) |
| `GET` | `/api/api-keys` | List your API keys |
| `POST` | `/api/api-keys` | Create an API key |
| `DELETE` | `/api/api-keys/{id}` | Delete an API key |
| `GET` | `/api/health` | Health check, with the database (used by the readiness probe) |
| `GET` | `/api/ready` | Readiness check |
| `GET` | `/api/live` | Liveness check, without the database (used by the liveness probe) |
