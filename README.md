# h8ber-mate

![h8ber-mate dashboard](doc/screen_dashboard_compressed.png)

**Intelligent Kubernetes deployment hibernation scheduler**

[![CI](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/ci.yml)
[![Release](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/release.yaml/badge.svg?branch=main)](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/release.yaml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.0+-blue)](https://www.typescriptlang.org/)

All-in-one service to automatically hibernate (scale to 0) your Kubernetes deployments based on time schedules.

[Features](#-features) • [Quick Start](#-quick-start) • [Installation](#-installation) • [Configuration](#-configuration) • [API](#-api) • [Development](#-development)

---

## Overview

**h8ber-mate** automatically scales down Kubernetes deployments during off-hours and scales them back up when needed. Reduce cloud costs and optimize cluster utilization without manual intervention.

**Use cases:**
- Development/staging environments during night hours
- Non-production workloads during weekends
- Cost optimization on cloud providers
- Energy-efficient cluster management

## Features

### Flexible Scheduling
- **Time-based scaling**: Define custom scale-down and scale-up times (HH:MM format)
- **Timezone support**: Configure schedules in your local timezone (e.g., `Europe/Paris`, `US/Central`)
- **Multiple schedules per deployment**: Combine night hibernation with lunch breaks or other windows
- **Preset templates**: Quick setup with common patterns (night, lunch break, evening)
- **Minute-precise execution**: Schedules execute at exactly HH:MM:00

### Security & Control
- **Namespace labeling**: Only namespaces with `h8ber-mate/enabled=true` label can be scheduled
- **Per-deployment control**: Enable/disable schedules individually
- **State restoration**: Automatically restores original replica count
- **Smart enable/disable**: Scales deployments intelligently when toggling schedules
- **Multi-user support**: Role-based access with namespace-scoped permissions
- **API keys**: Programmatic access for automation

### Modern UI
- **Real-time dashboard**: Monitor all schedules at a glance
- **Easy management**: Create, edit, and delete schedules with a clean interface
- **Status tracking**: See which deployments are currently hibernated
- **Responsive design**: Works on desktop, tablet, and mobile

### Production Ready
- **All-in-one deployment**: Single Docker image with backend + frontend
- **In-cluster execution**: Runs directly in your Kubernetes cluster
- **PostgreSQL backend**: The all-in-one manifest stores everything in a PostgreSQL StatefulSet
- **SQLite option**: No external database needed for local runs (the default when `DB_TYPE` is unset)
- **Persistent storage**: Schedules and users survive pod restarts (PostgreSQL on a PersistentVolume)
- **Health checks**: Built-in liveness and readiness probes
- **Minimal permissions**: RBAC with least privilege principle
- **Hardened image**: Distroless runtime (no shell, no package manager), runs as non-root with a read-only root filesystem
- **Multi-architecture**: Supports AMD64 and ARM64
- **GitOps friendly**: Automatic FluxCD/ArgoCD snooze labels

## Architecture

```
┌──────────────────────────────────────────────────────┐
│                    Kubernetes Cluster                │
│                                                      │
│  ┌───────────────────────────────────────────────┐   │
│  │              h8ber-mate Pod                   │   │
│  │                                               │   │
│  │  ┌──────────────┐        ┌─────────────────┐  │   │
│  │  │   FastAPI    │◄──────►│   React SPA     │  │   │
│  │  │   Backend    │        │   Frontend      │  │   │
│  │  └──────┬───────┘        └─────────────────┘  │   │
│  │         │                                     │   │
│  │         ├─────────► PostgreSQL (StatefulSet)  │   │
│  │         │            (PersistentVolume)       │   │
│  │         │                                     │   │
│  │  ┌──────▼────────┐                            │   │
│  │  │  Scheduler    │                            │   │
│  │  │  (APScheduler)│                            │   │
│  │  └──────┬────────┘                            │   │
│  └─────────┼─────────────────────────────────────┘   │
│            │                                         │
│            ▼                                         │
│  ┌─────────────────────────────────────────────┐     │
│  │        Kubernetes API Server                │     │
│  │  (Scale Deployments via Apps/v1 API)        │     │
│  └─────────────────────────────────────────────┘     │
│                                                      │
└──────────────────────────────────────────────────────┘
```

**Technology Stack**:
- **Backend**: Python 3.13 + FastAPI + APScheduler
- **Frontend**: React + TypeScript + Tailwind CSS
- **Database**: PostgreSQL (all-in-one manifest) or SQLite (default when `DB_TYPE` is unset)
- **Kubernetes Client**: Official Python kubernetes client
- **Container**: All-in-one Docker image (backend serves static frontend)

## Quick Start

### Prerequisites
- Kubernetes cluster (v1.21+)
- `kubectl` configured to access your cluster
- Cluster-admin permissions (for initial RBAC setup)

### 1. Label your namespaces

Only namespaces with the label `h8ber-mate/enabled=true` can create schedules:

```bash
kubectl label namespace my-dev-namespace h8ber-mate/enabled=true
kubectl label namespace my-staging-namespace h8ber-mate/enabled=true
```

### 2. Deploy h8ber-mate

```bash
kubectl apply -f https://raw.githubusercontent.com/mainmain-rl/h8ber-mate/main/k8s/all-in-one.yaml
```

### 3. Access the UI

```bash
kubectl port-forward -n h8ber-mate svc/h8ber-mate 8000:8000
```

Open **http://localhost:8000**

Default login: `admin` (change via `ADMIN_PASSWORD` environment variable)

### 4. Create your first schedule

1. Select a namespace and deployment
2. Set scale-down and scale-up times
3. Click "Create Schedule"

---

## Installation

### All-in-One Manifest (Recommended)

Deploy everything with a single command:

```bash
kubectl apply -f https://raw.githubusercontent.com/mainmain-rl/h8ber-mate/main/k8s/all-in-one.yaml
```

This creates:
- `h8ber-mate` namespace
- ServiceAccount with RBAC permissions
- Secret with the PostgreSQL, admin and JWT credentials (change them before deploying)
- PostgreSQL StatefulSet and Service, with a 1Gi PersistentVolume (`hostPath`) and its PersistentVolumeClaim
- Deployment (all-in-one image, `DB_TYPE=postgresql`)
- ClusterIP Service
- (Optional) Ingress

### Helm Chart (Coming Soon)

```bash
helm repo add h8ber-mate https://h8ber-mate.github.io/charts
helm install h8ber-mate h8ber-mate/h8ber-mate \
  --set admin.password=your-secure-password \
  --set timezone=Europe/Paris
```

---

## Configuration

### Environment Variables

| Variable | Description | Default | Required |
|----------|-------------|---------|----------|
| `DB_TYPE` | Database type: `sqlite` or `postgresql` | `sqlite` | No |
| `SQLITE_PATH` | Path to SQLite database file | `./data/h8ber-mate.db` | No |
| `DB_HOST` | PostgreSQL host | `localhost` | PostgreSQL only |
| `DB_PORT` | PostgreSQL port | `5432` | PostgreSQL only |
| `DB_USER` | PostgreSQL username | `h8ber-mate` | PostgreSQL only |
| `DB_PASSWORD` | PostgreSQL password | - | PostgreSQL only |
| `DB_DB` | PostgreSQL database name | `h8ber-mate` | PostgreSQL only |
| `ADMIN_EMAIL` | Admin user email | `admin@h8ber-mate.local` | No |
| `ADMIN_PASSWORD` | Admin login password | `admin` | No |
| `JWT_SECRET_KEY` | Secret key for JWT tokens | Auto-generated | No |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | JWT token expiration (minutes) | `30` | No |
| `TIMEZONE` | Timezone for schedules | `Europe/Paris` | No |
| `LOG_LEVEL` | Logging level | `INFO` | No |
| `FLUXCD_OPTION` | Add FluxCD snooze label | `false` | No |
| `ARGOCD_OPTION` | Add ArgoCD snooze label | `false` | No |

### Example: SQLite (default)

The all-in-one manifest uses PostgreSQL. With SQLite in Kubernetes, mount a PersistentVolumeClaim at `/app/data` (the folder of `SQLITE_PATH`): without one, the database lives in the container and every pod restart loses all schedules and users.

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
  ADMIN_PASSWORD: "your-secure-password"
```

### Example: PostgreSQL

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

On startup the app logs `Using PostgreSQL database at: postgres:5432/h8ber-mate`. `DB_USER` and `DB_PASSWORD` must not contain `@`.

### Resource Requirements

- **CPU**: 100m (requests), 300m (limits)
- **Memory**: 128Mi (requests), 256Mi (limits)
- **Storage**: 1Gi PersistentVolume for PostgreSQL

### RBAC Permissions

```yaml
rules:
  - apiGroups: [""]
    resources: ["namespaces"]
    verbs: ["get", "list"]
  - apiGroups: ["apps"]
    resources: ["deployments"]
    verbs: ["get", "list", "patch"]
```

---

## Usage

### 1. Enable Scheduling for a Namespace

```bash
kubectl label namespace my-app h8ber-mate/enabled=true
```

### 2. Create a Schedule

**Via the UI:**

1. Open h8ber-mate in your browser
2. Click **"New Schedule"**
3. Select namespace (only labeled namespaces appear)
4. Select deployment
5. Set scale-down time (e.g., `22:00`)
6. Set scale-up time (e.g., `08:00`)
7. Click **"Create Schedule"**

**Via API:**

```bash
# 1. Login to get token
curl -X POST http://localhost:8000/api/auth/login \
  -H "Content-Type: application/json" \
  -d '{"password": "admin"}'

# 2. Create schedule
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

### 3. Multiple Schedules Per Deployment

Create multiple schedules for the same deployment (e.g., night + lunch):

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

**Behavior**: Deployment scales down if **any** schedule is active. Scales up only when **no** schedule is active.

### 4. Monitor Schedules

**Dashboard**: Green = enabled, Red = disabled, "Currently scaled down" = hibernated

**Via API:**
```bash
curl http://localhost:8000/api/schedules -H "Authorization: Bearer YOUR_TOKEN"
```

### 5. Edit a Schedule

- **UI**: Click edit icon (✏️)
- **API**: `PATCH /api/schedules/{id}`

**Smart behavior:**
- Disabling a hibernated schedule → scales up immediately if no other enabled schedule is active
- Enabling during hibernation period → scales down immediately

### 6. Delete a Schedule

Deleting a schedule scales the deployment back up to its original replica count only when no remaining enabled schedule is active.

---

## How It Works

1. **Schedule Creation**: Saves current replica count as baseline
2. **Periodic Check**: APScheduler evaluates schedules every minute
3. **Scale Down**: At scale-down time, deployment → 0 replicas
4. **Scale Up**: At scale-up time, deployment → original replica count
5. **State Persistence**: All state saved in database (survives restarts)
6. **Timezone Aware**: All times interpreted in configured timezone

### Example Timeline

**Schedule**: Scale down 22:00, Scale up 08:00 (Europe/Paris)

```
07:00 ────► ✅ Running (3 replicas)
22:00 ────► 🌙 Scaled down to 0 (hibernation starts)
23:30 ────► 💤 Still hibernated (0 replicas)
08:00 ────► ☀️ Scaled up to 3 replicas
10:00 ────► ✅ Running normally (3 replicas)
```

---

## API Reference

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/api/auth/login` | Authenticate and get JWT token |
| `GET` | `/api/schedules` | List all schedules |
| `POST` | `/api/schedules` | Create a schedule |
| `GET` | `/api/schedules/{id}` | Get schedule details |
| `PATCH` | `/api/schedules/{id}` | Update a schedule |
| `DELETE` | `/api/schedules/{id}` | Delete a schedule |
| `GET` | `/api/users` | List users (admin) |
| `POST` | `/api/users` | Create user (admin) |
| `GET` | `/api/api-keys` | List API keys |
| `POST` | `/api/api-keys` | Create API key |
| `GET` | `/api/health` | Health check |

Full API documentation available at `/api/docs` (Swagger UI) when running.

---

## Development

### Prerequisites
- Python 3.13+
- Node.js 22+
- uv (Python package manager)
- Kubernetes cluster access (for testing)

### Backend

```bash
cd backend
uv sync
uv run python main.py
# API at http://localhost:8000
# Swagger docs at http://localhost:8000/api/docs
```

### Frontend

```bash
cd frontend
npm install
npm run dev
# UI at http://localhost:5173
```

### Testing

```bash
cd backend
uv run pytest tests/test_scheduler.py tests/test_schedule_models.py -v
```

### Build Docker Image

```bash
docker build -t h8ber-mate:dev .
```

---

## Troubleshooting

### Schedule Not Triggering

```bash
# Check scheduler is running
kubectl logs -n h8ber-mate -l app=h8ber-mate -f | grep "Scheduler started"

# Check schedule exists and is enabled
curl http://localhost:8000/api/schedules -H "Authorization: Bearer YOUR_TOKEN"

# Check timezone
kubectl get deployment -n h8ber-mate h8ber-mate -o jsonpath='{.spec.template.spec.containers[0].env[?(@.name=="TIMEZONE")].value}'
```

### Permission Denied

```bash
kubectl auth can-i get deployments --as=system:serviceaccount:h8ber-mate:h8ber-mate -n my-namespace
kubectl auth can-i patch deployments --as=system:serviceaccount:h8ber-mate:h8ber-mate -n my-namespace
```

### Namespace Not in Dropdown

```bash
# Check label exists
kubectl get namespace my-namespace -o jsonpath='{.metadata.labels.h8ber-mate/enabled}'
# Should output: true

# Add if missing
kubectl label namespace my-namespace h8ber-mate/enabled=true
```

### Debugging the Container

The image is [distroless](https://github.com/GoogleContainerTools/distroless): it has no shell, so `kubectl exec ... -- sh` does not work. Attach an ephemeral debug container that shares the pod's process namespace instead:

```bash
POD=$(kubectl get pod -n h8ber-mate -l app=h8ber-mate -o name | head -n 1)
kubectl debug -n h8ber-mate -it "$POD" --image=busybox:1.37 --target=h8ber-mate
```

### Reset Database (⚠️ deletes all schedules)

Drop and recreate the PostgreSQL database while the app is stopped; on startup the app recreates its tables and the admin user from `ADMIN_EMAIL` / `ADMIN_PASSWORD`:

```bash
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=0
kubectl -n h8ber-mate exec postgres-0 -- sh -c 'dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=1
```

Deleting the PersistentVolumeClaim does not erase the data: the PersistentVolume uses `persistentVolumeReclaimPolicy: Retain` and a `hostPath` on the node (`/mnt/data/postgres`).

---

## Contributing

Contributions welcome!

1. Clone the repository
2. Create feature branch (`git checkout -b dev-feature/amazing-feature`)
3. Commit changes (`git commit -m 'feat: some amazing feature'`)
4. Push to branch (`git push origin dev-feature/amazing-feature`)
5. Open a Pull Request

Pull request titles must follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/): the squash-merge title becomes the changelog entry and decides the next version.

### Dev images

Pushing a branch named `dev-*` publishes a preview image tagged with the branch name, e.g. `dev-my-fix` → `ghcr.io/mainmain-rl/h8ber-mate:dev-my-fix`. Dev images are for testing only, never an official release.

### Release process

Releases are automated with [Release Please](https://github.com/googleapis/release-please) and the `release` workflow, with a tested release candidate and a manual approval before the real tag is created. Versions come from the conventional commit titles merged into `main`: `fix:` → patch, `feat:` → minor, `feat!:` / `BREAKING CHANGE:` → major; `perf:`, `refactor:`, `revert:` → patch; `ci:`, `chore:`, `docs:`, `test:`, `build:` do not trigger a release on their own.

```
release PR merged ─▶ tests ─▶ candidate X.Y.Z-rc.N ─▶ e2e (kind, amd64 + arm64) ─▶ pre-release vX.Y.Z-rc.N ─▶ ⏸ approval ─▶ X.Y.Z / X.Y / latest + tag vX.Y.Z + GitHub Release
```

1. **Release PR:** on every push to `main`, Release Please keeps a PR `chore(main): release X.Y.Z` up to date (version + `CHANGELOG.md`). Merge it when you want to release. To force a version, set `release-as` in `release-please-config.json` (and remove it after the release).
2. **Candidate:** the merge starts the `release` workflow: lint and unit tests, image `X.Y.Z-rc.N` (Trivy scan, SBOM, provenance; the image already reports `X.Y.Z` on `/api/health`), Kubernetes end-to-end tests on that exact image digest (kind, amd64 + arm64), then a GitHub **pre-release** `vX.Y.Z-rc.N`.
3. **Approve:** the `promote` job waits for a reviewer of the `production` environment (Actions → the run → *Review deployments*). You can deploy `ghcr.io/mainmain-rl/h8ber-mate:X.Y.Z-rc.N` and try it first. Rejecting stops the release; the next push to `main` builds a new candidate (`rc.N+1`).
4. **Promotion:** on approval, the **same image digest** is retagged `X.Y.Z`, `X.Y` and `latest` (no rebuild), tag `vX.Y.Z` and its GitHub Release (notes from `CHANGELOG.md`) are created, and the release PR is labelled `autorelease: tagged`.

**One-time setup:** an environment `production` with at least one required reviewer and deployments limited to `main` (the workflow refuses to release otherwise), and a `RELEASE_PLEASE_TOKEN` secret (fine-grained PAT or GitHub App token with Contents + Pull requests read/write) so the release PR triggers the CI checks.

**Manual fallback:** pushing a tag `vX.Y.Z` (or `vX.Y.Z-suffix` for a pre-release) still runs `tagged-image-publisher`, which tests, builds, publishes and creates the GitHub Release. Tags created by the `release` workflow use the default token and do not trigger it.

---

## License

MIT License - see [LICENSE](LICENSE) for details.

---

## Acknowledgments

- [FastAPI](https://fastapi.tiangolo.com/)
- [React](https://react.dev/)
- [Kubernetes Python Client](https://github.com/kubernetes-client/python)
- [APScheduler](https://apscheduler.readthedocs.io/)
- [Tailwind CSS](https://tailwindcss.com/)

---

## Support

- [Documentation](https://github.com/mainmain-rl/h8ber-mate/wiki)
- [Issue Tracker](https://github.com/mainmain-rl/h8ber-mate/issues)
- [Discussions](https://github.com/mainmain-rl/h8ber-mate/discussions)

---

<div align="center">

Made for the Kubernetes community

⭐ Star us on GitHub if you find this project useful!

</div>
