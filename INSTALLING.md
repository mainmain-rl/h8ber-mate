# Installing h8ber-mate

This guide deploys h8ber-mate into a Kubernetes cluster. For the settings you can change, see [CONFIGURATION.md](CONFIGURATION.md). To run it from source for development, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Prerequisites

- Kubernetes cluster (v1.21+)
- `kubectl` configured to access your cluster
- Helm 3.8+ (OCI registry support) for the Helm chart
- Cluster-admin permissions (for the initial RBAC setup)

## Quick start

### 1. Label your namespaces

Only namespaces with the label `h8ber-mate/enabled=true` can have schedules:

```bash
kubectl label namespace my-dev-namespace h8ber-mate/enabled=true
kubectl label namespace my-staging-namespace h8ber-mate/enabled=true
```

### 2. Deploy h8ber-mate

Install the Helm chart from GitHub Container Registry, pinned to a release:

```bash
VERSION=0.2.1 # x-release-please-version
helm install h8ber-mate oci://ghcr.io/mainmain-rl/charts/h8ber-mate \
  --version "$VERSION" \
  --namespace h8ber-mate --create-namespace
```

This uses SQLite on a PersistentVolumeClaim. For PostgreSQL in the cluster add
`--set database.type=postgresql`; for a PostgreSQL server you already run, see
[the chart's database options](charts/h8ber-mate/README.md#database-examples). The admin password is
generated; read it with:

```bash
kubectl -n h8ber-mate get secret h8ber-mate -o jsonpath='{.data.ADMIN_PASSWORD}' | base64 -d
```

> The chart is published from the first release that includes it. Before that, install it from a
> clone (`helm install h8ber-mate ./charts/h8ber-mate -n h8ber-mate --create-namespace`) or use the
> [all-in-one manifest](#without-helm-the-all-in-one-manifest).

### 3. Open the UI

```bash
kubectl port-forward -n h8ber-mate svc/h8ber-mate 8000:80
```

Open **http://localhost:8000** and sign in as `admin@example.com` (`auth.adminEmail`) with the generated password, or with the `ADMIN_EMAIL` and `ADMIN_PASSWORD` of the Secret if you used the all-in-one manifest.

### 4. Create your first schedule

1. Select a namespace and a deployment
2. Set the scale-down and scale-up times
3. Click **Create Schedule**

See [USAGE.md](USAGE.md) for more.

## Helm chart

The chart lives in [`charts/h8ber-mate`](charts/h8ber-mate) and is published with each release as
`oci://ghcr.io/mainmain-rl/charts/h8ber-mate`, with the same version as the app. Its
[README](charts/h8ber-mate/README.md) lists every value. The database is chosen with `database.type`:

| `database.type` | Where the data lives |
|---|---|
| `sqlite` (default) | A SQLite file on a PersistentVolumeClaim |
| `postgresql` | A PostgreSQL StatefulSet deployed by the chart |
| `externalPostgresql` | A PostgreSQL server you already run, in the cluster or outside |

Upgrade with:

```bash
helm upgrade h8ber-mate oci://ghcr.io/mainmain-rl/charts/h8ber-mate --version <new version> \
  --namespace h8ber-mate --reuse-values
```

## Without Helm: the all-in-one manifest

Download the manifest, change the credentials in the `h8ber-mate-secrets` Secret, then apply it:

```bash
curl -LO https://raw.githubusercontent.com/mainmain-rl/h8ber-mate/main/k8s/all-in-one.yaml
# edit the Secret: POSTGRES_PASSWORD, ADMIN_EMAIL, ADMIN_PASSWORD, JWT_SECRET_KEY (openssl rand -hex 32)
kubectl apply -f all-in-one.yaml
```

`k8s/all-in-one.yaml` creates:

- the `h8ber-mate` namespace
- a ServiceAccount, ClusterRole and ClusterRoleBinding (see [RBAC permissions](CONFIGURATION.md#rbac-permissions))
- the `h8ber-mate-secrets` Secret with the PostgreSQL, admin and JWT credentials (change them before deploying)
- a PostgreSQL StatefulSet and Service, with a 1Gi PersistentVolume (`hostPath`) and its PersistentVolumeClaim
- the h8ber-mate Deployment (all-in-one image, `DB_TYPE=postgresql`)
- a ClusterIP Service on port 80 (the container listens on 8000)

It does not create an Ingress: add your own if you want to expose the UI outside the cluster.

## Images

Images are published on `ghcr.io/mainmain-rl/h8ber-mate` for AMD64 and ARM64:

- `latest`, `X.Y` and `X.Y.Z`: official releases
- `X.Y.Z-rc.N`: release candidates, see [RELEASING.md](RELEASING.md)
- `dev-*`: preview images built from `dev-*` branches, for testing only
