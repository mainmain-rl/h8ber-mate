# Configuring h8ber-mate

h8ber-mate is configured with environment variables. In Kubernetes, set them on the Deployment, and keep passwords and keys in a Secret.

## Environment variables

| Variable | Description | Default |
|----------|-------------|---------|
| `DB_TYPE` | Database type: `sqlite` or `postgresql` | `sqlite` |
| `SQLITE_PATH` | Path to the SQLite database file | `./data/h8ber-mate.db` |
| `DB_HOST` | PostgreSQL host | `127.0.0.1` |
| `DB_PORT` | PostgreSQL port | `5432` |
| `DB_USER` | PostgreSQL username (no `@`) | `h8ber-mate` |
| `DB_PASSWORD` | PostgreSQL password (no `@`) | `mysecretpassword` |
| `DB_DB` | PostgreSQL database name | `h8ber-mate` |
| `ADMIN_EMAIL` | Email of the admin user created at startup | `admin@h8ber-mate.local` |
| `ADMIN_PASSWORD` | Password of the admin user. The default is refused unless `ENVIRONMENT=development` | `admin` |
| `JWT_SECRET_KEY` | Secret key that signs JWT tokens | random at each start |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime, in minutes | `15` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | Refresh token lifetime, in days | `7` |
| `TIMEZONE` | Timezone the schedule times are read in | `Europe/Paris` |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR` or `CRITICAL` | `INFO` |
| `PORT` | HTTP port | `8000` |
| `ENVIRONMENT` | `development`, `staging` or `production` | `production` |
| `FORWARDED_ALLOW_IPS` | Addresses or ranges of the proxies in front of the app, comma-separated. Behind an ingress, set it to the ingress controller's range: otherwise all users share one login limit and the audit log shows the proxy's address | `127.0.0.1` |
| `FLUXCD_OPTION` | Add the FluxCD snooze annotation while a deployment is scaled down | `false` |
| `ARGOCD_OPTION` | Pause the ArgoCD Application while a deployment is scaled down ([setup](INSTALLING.md#argocd)) | `false` |
| `ARGOCD_NAMESPACE` | Namespace of the ArgoCD Applications | `argocd` |

The PostgreSQL settings are only read when `DB_TYPE=postgresql`.

Always set `JWT_SECRET_KEY` in production: with the random default, every restart signs everyone out. Generate one with `openssl rand -hex 32`.

## Database

With the Helm chart, pick the database with `database.type` (`sqlite`, `postgresql` or `externalPostgresql`): the chart sets the variables below for you. See [Choosing the database](INSTALLING.md#choosing-the-database). The rest of this section is for the all-in-one manifest or your own manifests.

### PostgreSQL (all-in-one manifest)

This is what `k8s/all-in-one.yaml` does: the app container reads its PostgreSQL settings from the `h8ber-mate-secrets` Secret, and `DB_HOST` is the `postgres` Service in the same namespace.

```yaml
env:
  - name: DB_TYPE
    value: "postgresql"   # without it, the app silently falls back to SQLite
  - name: DB_HOST
    value: "postgres"
  - name: DB_PORT
    value: "5432"
  - name: DB_USER
    valueFrom:
      secretKeyRef:
        name: h8ber-mate-secrets
        key: POSTGRES_USER
  - name: DB_PASSWORD
    valueFrom:
      secretKeyRef:
        name: h8ber-mate-secrets
        key: POSTGRES_PASSWORD
  - name: DB_DB
    valueFrom:
      secretKeyRef:
        name: h8ber-mate-secrets
        key: POSTGRES_DB
```

On startup the app logs `Using PostgreSQL database at: postgres:5432/h8ber-mate`.

### SQLite

SQLite is the default when `DB_TYPE` is unset, and needs no external database. In Kubernetes, mount a PersistentVolumeClaim at `/app/data` (the folder of `SQLITE_PATH`): without one, the database lives in the container and every pod restart loses all schedules and users.

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: h8ber-mate-config
  namespace: h8ber-mate
data:
  DB_TYPE: "sqlite"
  SQLITE_PATH: "./data/h8ber-mate.db"
  TIMEZONE: "America/New_York"
  LOG_LEVEL: "INFO"
```

Put `ADMIN_PASSWORD` and `JWT_SECRET_KEY` in a Secret, not in the ConfigMap.

## Resource requirements

The all-in-one manifest sets:

- **CPU**: 100m (requests), 300m (limits)
- **Memory**: 128Mi (requests), 256Mi (limits)
- **Storage**: 1Gi PersistentVolume for PostgreSQL

## RBAC permissions

The ClusterRole in `k8s/all-in-one.yaml`:

```yaml
rules:
  - apiGroups: [""]
    resources: ["namespaces"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["apps"]
    resources: ["deployments"]
    verbs: ["get", "list", "watch", "update", "patch"]
  - apiGroups: ["apps"]
    resources: ["deployments/status"]
    verbs: ["get", "list", "watch"]
```
