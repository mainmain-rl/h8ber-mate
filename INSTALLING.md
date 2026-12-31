# Installing h8ber-mate

This guide deploys h8ber-mate into a Kubernetes cluster. For the settings you can change, see [CONFIGURATION.md](CONFIGURATION.md). To run it from source for development, see [CONTRIBUTING.md](CONTRIBUTING.md).

## Prerequisites

- Kubernetes cluster (v1.21+)
- `kubectl` configured to access your cluster
- Helm 3.14+ for the Helm chart
- Cluster-admin permissions (for the initial RBAC setup)

## Quick start

### 1. Label your namespaces

Only namespaces with the label `h8ber-mate/enabled=true` can have schedules:

```bash
kubectl label namespace my-dev-namespace h8ber-mate/enabled=true
kubectl label namespace my-staging-namespace h8ber-mate/enabled=true
```

### 2. Deploy h8ber-mate

Add the Helm repository, then install the chart pinned to a release:

```bash
helm repo add h8ber-mate https://mainmain-rl.github.io/h8ber-mate
helm repo update
VERSION=0.2.2 # x-release-please-version
helm install h8ber-mate h8ber-mate/h8ber-mate \
  --version "$VERSION" \
  --namespace h8ber-mate --create-namespace
```

This uses SQLite on a PersistentVolumeClaim. For PostgreSQL in the cluster add
`--set database.type=postgresql`; for a PostgreSQL server you already run, see
[Choosing the database](#choosing-the-database). The admin password is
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

The chart lives in [`charts/h8ber-mate`](charts/h8ber-mate) and is published with each release, with the same version as the app. It always runs
**one replica**: the scheduler runs inside the pod, so a second replica would run every schedule twice.

Pass your settings with `-f my-values.yaml` or `--set`. To list the versions and see the values of one:

```bash
helm search repo h8ber-mate --versions   # every published version
helm show values h8ber-mate/h8ber-mate --version "$VERSION"
```

The admin password and the JWT signing key are generated on install and kept on upgrades. Upgrade with:

```bash
helm repo update
helm upgrade h8ber-mate h8ber-mate/h8ber-mate --version <new version> \
  --namespace h8ber-mate --reset-then-reuse-values
```

`helm uninstall` keeps the generated Secrets and the database volume, so reinstalling under the same
release name finds the data again. Delete them by hand to start from scratch.

The same chart is also in GitHub Container Registry, which needs no `helm repo add`:

```bash
helm install h8ber-mate oci://ghcr.io/mainmain-rl/charts/h8ber-mate --version "$VERSION" \
  --namespace h8ber-mate --create-namespace
```

### Choosing the database

#### SQLite (default)

```yaml
database:
  type: sqlite
  sqlite:
    persistence:
      size: 1Gi
      storageClass: ""        # "" = cluster default
      existingClaim: ""       # or reuse a PVC you created
```

The deployment uses the `Recreate` strategy so the old pod releases the ReadWriteOnce volume
before the new one starts. The PVC is annotated `helm.sh/resource-policy: keep`: it survives
`helm uninstall`. With `persistence.enabled: false` the database lives in an `emptyDir` and is
lost whenever the pod is replaced.

#### PostgreSQL in the cluster

```yaml
database:
  type: postgresql
  postgresql:
    auth:
      username: h8ber-mate
      database: h8ber-mate
      password: ""            # generated when empty, or:
      existingSecret: ""      # Secret holding the password
      existingSecretPasswordKey: password
    persistence:
      size: 1Gi
```

The chart creates a `<release>-postgresql` StatefulSet and Service (`postgres:18-alpine`) with a
volume per pod from `volumeClaimTemplates`.

#### External PostgreSQL

```yaml
database:
  type: externalPostgresql
  external:
    host: my-db.example.com   # or a Service name such as postgres.db.svc.cluster.local
    port: 5432
    username: h8ber-mate
    database: h8ber-mate
    existingSecret: my-db     # Secret in the release namespace...
    existingSecretPasswordKey: password
    # password: "..."         # ...or the password itself
```

The database must exist; h8ber-mate creates its tables on startup. An init container waits until
the server accepts connections (`database.waitForDatabase.enabled`).

The application refuses a database username or password that contains `@`; the chart fails the
install when it sees one in its values.

### Chart values

| Key | Default | Description |
|-----|---------|-------------|
| `image.repository` | `ghcr.io/mainmain-rl/h8ber-mate` | Image |
| `image.tag` | chart `appVersion` | Image tag |
| `config.timezone` | `Europe/Paris` | Timezone of schedule times |
| `config.logLevel` | `INFO` | Log level |
| `config.accessTokenExpireMinutes` | `15` | Access token lifetime |
| `config.forwardedAllowIps` | `""` | Addresses of the ingress controller, so each user gets their own login limit |
| `config.fluxcdOption` | `false` | Add the FluxCD snooze annotation while a deployment is off |
| `config.argocdOption` | `false` | Pause the ArgoCD Application while a deployment is off, see [ArgoCD](#argocd) |
| `config.argocdNamespace` | `argocd` | Namespace of the ArgoCD Applications |
| `extraEnv` | `[]` | Extra container environment variables |
| `auth.adminEmail` | `admin@example.com` | Admin user created on first start |
| `auth.adminPassword` | generated | Admin password |
| `auth.jwtSecretKey` | generated | JWT signing key |
| `auth.existingSecret` | `""` | Secret with `ADMIN_EMAIL`, `ADMIN_PASSWORD`, `JWT_SECRET_KEY` |
| `database.type` | `sqlite` | `sqlite`, `postgresql` or `externalPostgresql` |
| `database.sqlite.persistence.*` | enabled, 1Gi | SQLite PVC |
| `database.postgresql.*` | | In-cluster PostgreSQL (image, auth, persistence, resources, scheduling) |
| `database.external.*` | | External PostgreSQL connection |
| `database.waitForDatabase.enabled` | `true` | Wait for PostgreSQL before starting |
| `serviceAccount.create` | `true` | Create the ServiceAccount |
| `rbac.create` | `true` | ClusterRole to read namespaces and scale deployments |
| `service.type` / `service.port` | `ClusterIP` / `80` | Service |
| `ingress.*` | disabled | Ingress |
| `resources`, `nodeSelector`, `tolerations`, `affinity` | | Pod settings |

See [values.yaml](charts/h8ber-mate/values.yaml) for every key.

### Moving from `k8s/all-in-one.yaml`

The chart does not reuse the manifest's resource names (`postgres`, `h8ber-mate-secrets`, the
`postgres-data` volume). To keep existing data, either point the chart at the existing
PostgreSQL with `database.type: externalPostgresql` and `database.external.host: postgres`, or
dump and restore it into the chart's PostgreSQL.

## Without Helm: the all-in-one manifest

Download the manifest, create the `h8ber-mate-secrets` Secret, then apply it:

```bash
curl -LO https://raw.githubusercontent.com/mainmain-rl/h8ber-mate/main/k8s/all-in-one.yaml
kubectl create namespace h8ber-mate
kubectl create secret generic h8ber-mate-secrets -n h8ber-mate \
  --from-literal=POSTGRES_USER=h8ber-mate \
  --from-literal=POSTGRES_DB=h8ber-mate \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 24)" \
  --from-literal=ADMIN_EMAIL=you@example.com \
  --from-literal=ADMIN_PASSWORD='choose-your-own' \
  --from-literal=JWT_SECRET_KEY="$(openssl rand -hex 32)"
kubectl apply -f all-in-one.yaml
```

`k8s/all-in-one.yaml` creates:

- the `h8ber-mate` namespace
- a ServiceAccount, ClusterRole and ClusterRoleBinding (see [RBAC permissions](CONFIGURATION.md#rbac-permissions))
- a PostgreSQL StatefulSet and Service, with a 1Gi PersistentVolumeClaim on the default StorageClass of the cluster
- the h8ber-mate Deployment (all-in-one image, `DB_TYPE=postgresql`)
- a ClusterIP Service on port 80 (the container listens on 8000)

It does not create an Ingress: add your own if you want to expose the UI outside the cluster.

Upgrading an existing install keeps its Secret. If it still holds the placeholder JWT key from an earlier manifest, h8ber-mate now refuses to start: set a new `JWT_SECRET_KEY` first.

Earlier manifests stored PostgreSQL in a folder of one node (`hostPath`): if the pod moves to another node, it starts with an empty database. Kubernetes cannot change an existing PersistentVolumeClaim, so applying the new manifest on such an install reports an error for `postgres-data` and keeps the old volume. To move to the new one:

```bash
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=0
kubectl -n h8ber-mate exec postgres-0 -- sh -c 'pg_dump -U "$POSTGRES_USER" "$POSTGRES_DB"' > h8ber-mate.sql   # check this file before going on
kubectl -n h8ber-mate delete statefulset/postgres pvc/postgres-data
kubectl apply -f all-in-one.yaml
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=0
kubectl -n h8ber-mate rollout status statefulset/postgres
kubectl -n h8ber-mate exec postgres-0 -- sh -c 'dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
kubectl -n h8ber-mate exec -i postgres-0 -- sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"' < h8ber-mate.sql
kubectl -n h8ber-mate scale deployment/h8ber-mate --replicas=1
```

The old files stay on the node in `/mnt/data/postgres`, and the old volume (`postgres-pv`) stays in the cluster until you delete it.

## Images

Images are published on `ghcr.io/mainmain-rl/h8ber-mate` for AMD64 and ARM64:

- `latest`, `X.Y` and `X.Y.Z`: official releases
- `X.Y.Z-rc.N`: release candidates, see [RELEASING.md](RELEASING.md)
- `dev-*`: preview images built from `dev-*` branches, for testing only

## ArgoCD

With `ARGOCD_OPTION=true` (Helm: `config.argocdOption`), h8ber-mate sets `argocd.argoproj.io/skip-reconcile: "true"` on the Application that owns a deployment before turning it off, and removes it when every deployment it turned off in that Application is back on.

The Helm chart adds the permissions for this. With the all-in-one manifest, set `ARGOCD_OPTION` to `"true"` and apply:

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: Role
metadata:
  name: h8ber-mate-argocd
  namespace: argocd
rules:
  - apiGroups: ["argoproj.io"]
    resources: ["applications"]
    verbs: ["get", "list", "patch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: RoleBinding
metadata:
  name: h8ber-mate-argocd
  namespace: argocd
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: Role
  name: h8ber-mate-argocd
subjects:
  - kind: ServiceAccount
    name: h8ber-mate-service-account
    namespace: h8ber-mate
```

- The `patch` permission covers the whole Application, so it also lets h8ber-mate **change what ArgoCD deploys**.
- `skip-reconcile` is **alpha** in ArgoCD (2.7 and later).
- The **whole Application** stops syncing while any of its deployments is off.
- Without these permissions, or for Applications outside `ARGOCD_NAMESPACE`, deployments are scaled without the pause and a warning is logged.
- Turn all apps back on before setting `ARGOCD_OPTION=false`, or their Applications stay paused.
- An ApplicationSet removes annotations it does not know. Keep these two with `spec.preservedFields.annotations: ["argocd.argoproj.io/skip-reconcile", "h8ber-mate/paused-deployments"]`.
