# h8ber-mate

![h8ber-mate dashboard](doc/screen_dashboard_compressed.png)

**Intelligent Kubernetes deployment hibernation scheduler**

[![CI](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/ci.yml)
[![Release](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/release.yaml/badge.svg?branch=main)](https://github.com/mainmain-rl/h8ber-mate/actions/workflows/release.yaml)
[![License](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.13+](https://img.shields.io/badge/python-3.13+-blue.svg)](https://www.python.org/downloads/)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.0+-blue)](https://www.typescriptlang.org/)

All-in-one service to automatically hibernate (scale to 0) your Kubernetes deployments based on time schedules.

[Installing](INSTALLING.md) • [Configuration](CONFIGURATION.md) • [Usage & API](USAGE.md) • [Troubleshooting](TROUBLESHOOTING.md) • [Contributing](CONTRIBUTING.md)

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
- **Health checks**: Built-in health endpoint used by the liveness and readiness probes
- **Minimal permissions**: RBAC with least privilege principle
- **Hardened image**: Distroless runtime (no shell, no package manager), runs as non-root with a read-only root filesystem
- **Multi-architecture**: Supports AMD64 and ARM64
- **GitOps friendly**: Automatic FluxCD/ArgoCD snooze annotations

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

```bash
# 1. Allow h8ber-mate to schedule deployments in a namespace
kubectl label namespace my-dev-namespace h8ber-mate/enabled=true

# 2. Install the Helm chart, pinned to a release (database options: see INSTALLING.md)
helm repo add h8ber-mate https://mainmain-rl.github.io/h8ber-mate
helm install h8ber-mate h8ber-mate/h8ber-mate \
  --version 0.2.1 --namespace h8ber-mate --create-namespace # x-release-please-version

# 3. Open the UI at http://localhost:8000
kubectl port-forward -n h8ber-mate svc/h8ber-mate 8000:80
```

Then sign in as `admin@example.com` with the generated password (`kubectl -n h8ber-mate get secret h8ber-mate -o jsonpath='{.data.ADMIN_PASSWORD}' | base64 -d`), pick a namespace and a deployment, and set the scale-down and scale-up times.

## Documentation

| Guide | What it covers |
|-------|----------------|
| [INSTALLING.md](INSTALLING.md) | Prerequisites, Helm chart and database choice, all-in-one manifest, images |
| [CONFIGURATION.md](CONFIGURATION.md) | Environment variables, PostgreSQL or SQLite, resources, RBAC |
| [USAGE.md](USAGE.md) | Creating and managing schedules, how hibernation works, API reference |
| [TROUBLESHOOTING.md](TROUBLESHOOTING.md) | Common problems, debugging the container, resetting the database |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, tests, branches and pull request titles |
| [RELEASING.md](RELEASING.md) | How releases are built, approved and published |
| [SECURITY.md](SECURITY.md) | Reporting a vulnerability |
| [CHANGELOG.md](CHANGELOG.md) | Release notes |

The API documentation (Swagger UI) is served at `/api/docs` on a running instance.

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

- [Issue Tracker](https://github.com/mainmain-rl/h8ber-mate/issues)

---

<div align="center">

Made for the Kubernetes community

⭐ Star us on GitHub if you find this project useful!

</div>
