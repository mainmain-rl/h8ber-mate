# h8ber-mate Helm chart

Installs [h8ber-mate](https://github.com/mainmain-rl/h8ber-mate), the Kubernetes deployment
hibernation scheduler, with SQLite (default), a PostgreSQL deployed by the chart, or an external
PostgreSQL (`database.type`).

```bash
VERSION=0.2.1 # x-release-please-version
helm install h8ber-mate oci://ghcr.io/mainmain-rl/charts/h8ber-mate \
  --version "$VERSION" \
  --namespace h8ber-mate --create-namespace
```

The full guide (database options, every value, upgrades, moving from the all-in-one manifest) is in
[INSTALLING.md](https://github.com/mainmain-rl/h8ber-mate/blob/main/INSTALLING.md#helm-chart).
Every value is described in [values.yaml](values.yaml).
