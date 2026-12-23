# h8ber-mate Helm chart

Installs [h8ber-mate](https://github.com/mainmain-rl/h8ber-mate), the Kubernetes deployment
hibernation scheduler, with the database of your choice:

| `database.type`      | Where the data lives                                             |
|----------------------|------------------------------------------------------------------|
| `sqlite` (default)   | A SQLite file on a PersistentVolumeClaim mounted in the pod       |
| `postgresql`         | A PostgreSQL StatefulSet deployed by this chart, in the cluster   |
| `externalPostgresql` | A PostgreSQL server you already run, in this cluster or elsewhere |

The chart always runs **one replica**: the scheduler runs inside the pod, so a second replica
would execute every schedule twice.

## Install

The chart is published to GitHub Container Registry with each release, under the same version
as the app. Pin the version you want:

```bash
VERSION=0.2.1 # x-release-please-version
helm install h8ber-mate oci://ghcr.io/mainmain-rl/charts/h8ber-mate \
  --version "$VERSION" \
  --namespace h8ber-mate --create-namespace
```

Pass your settings with `-f my-values.yaml` or `--set`, for example
`--set database.type=postgresql`. To see every value of a version:

```bash
helm show values oci://ghcr.io/mainmain-rl/charts/h8ber-mate --version "$VERSION"
```

Upgrade to a newer release with `helm upgrade h8ber-mate oci://ghcr.io/mainmain-rl/charts/h8ber-mate --version <new version> --namespace h8ber-mate --reuse-values`.

The first published chart comes with the first release after the chart was added. Until then, or
to test unreleased changes, install from a clone of the repository:

```bash
helm install h8ber-mate ./charts/h8ber-mate --namespace h8ber-mate --create-namespace
```

Then label every namespace h8ber-mate may schedule:

```bash
kubectl label namespace <namespace> h8ber-mate/enabled=true
```

The admin password and the JWT signing key are generated on install and kept on upgrades. Read the
password with:

```bash
kubectl -n h8ber-mate get secret h8ber-mate -o jsonpath='{.data.ADMIN_PASSWORD}' | base64 -d
```

## Database examples

### SQLite (default)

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

### PostgreSQL in the cluster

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

### External PostgreSQL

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

## Values

| Key | Default | Description |
|-----|---------|-------------|
| `image.repository` | `ghcr.io/mainmain-rl/h8ber-mate` | Image |
| `image.tag` | chart `appVersion` | Image tag |
| `config.timezone` | `Europe/Paris` | Timezone of schedule times |
| `config.logLevel` | `INFO` | Log level |
| `config.accessTokenExpireMinutes` | `30` | Access token lifetime |
| `config.fluxcdOption` / `config.argocdOption` | `false` | Add FluxCD / ArgoCD snooze labels |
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

See [values.yaml](values.yaml) for every key.

## Moving from `k8s/all-in-one.yaml`

The chart does not reuse the manifest's resource names (`postgres`, `h8ber-mate-secrets`, the
hostPath PersistentVolume). To keep existing data, either point the chart at the existing
PostgreSQL with `database.type: externalPostgresql` and `database.external.host: postgres`, or
dump and restore it into the chart's PostgreSQL.
