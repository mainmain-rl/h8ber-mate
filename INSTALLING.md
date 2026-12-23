# Installing h8ber-mate

This guide deploys h8ber-mate into a Kubernetes cluster. For the settings you can change, see [CONFIGURATION.md](CONFIGURATION.md). To run it from source for development, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Prerequisites

- Kubernetes cluster (v1.21+)
- `kubectl` configured to access your cluster
- Cluster-admin permissions (for the initial RBAC setup)

## Quick start

### 1. Label your namespaces

Only namespaces with the label `h8ber-mate/enabled=true` can have schedules:

```bash
kubectl label namespace my-dev-namespace h8ber-mate/enabled=true
kubectl label namespace my-staging-namespace h8ber-mate/enabled=true
```

### 2. Deploy h8ber-mate

Download the all-in-one manifest, change the credentials in the `h8ber-mate-secrets` Secret, then apply it:

```bash
curl -LO https://raw.githubusercontent.com/mainmain-rl/h8ber-mate/main/k8s/all-in-one.yaml
# edit the Secret: POSTGRES_PASSWORD, ADMIN_EMAIL, ADMIN_PASSWORD, JWT_SECRET_KEY (openssl rand -hex 32)
kubectl apply -f all-in-one.yaml
```

### 3. Open the UI

```bash
kubectl port-forward -n h8ber-mate svc/h8ber-mate 8000:80
```

Open **http://localhost:8000** and sign in with the `ADMIN_EMAIL` and `ADMIN_PASSWORD` from the Secret.

### 4. Create your first schedule

1. Select a namespace and a deployment
2. Set the scale-down and scale-up times
3. Click **Create Schedule**

See [USAGE.md](USAGE.md) for more.

## What the all-in-one manifest creates

`k8s/all-in-one.yaml` creates:

- the `h8ber-mate` namespace
- a ServiceAccount, ClusterRole and ClusterRoleBinding (see [RBAC permissions](CONFIGURATION.md#rbac-permissions))
- the `h8ber-mate-secrets` Secret with the PostgreSQL, admin and JWT credentials (change them before deploying)
- a PostgreSQL StatefulSet and Service, with a 1Gi PersistentVolume (`hostPath`) and its PersistentVolumeClaim
- the h8ber-mate Deployment (all-in-one image, `DB_TYPE=postgresql`)
- a ClusterIP Service on port 80 (the container listens on 8000)

It does not create an Ingress: add your own if you want to expose the UI outside the cluster.

## Helm chart (coming soon)

A Helm chart is planned but not published yet.

## Images

Images are published on `ghcr.io/mainmain-rl/h8ber-mate` for AMD64 and ARM64:

- `latest`, `X.Y` and `X.Y.Z`: official releases
- `X.Y.Z-rc.N`: release candidates, see [RELEASING.md](RELEASING.md)
- `dev-*`: preview images built from `dev-*` branches, for testing only
