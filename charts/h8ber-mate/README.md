# h8ber-mate Helm chart

Installs [h8ber-mate](https://github.com/mainmain-rl/h8ber-mate), the Kubernetes deployment
hibernation scheduler, with SQLite (default), a PostgreSQL deployed by the chart, or an external
PostgreSQL (`database.type`).

```bash
helm repo add h8ber-mate https://mainmain-rl.github.io/h8ber-mate
helm repo update
VERSION=0.2.1 # x-release-please-version
helm install h8ber-mate h8ber-mate/h8ber-mate \
  --version "$VERSION" \
  --namespace h8ber-mate --create-namespace
```

The full guide (database options, every value, upgrades, moving from the all-in-one manifest) is in
[INSTALLING.md](https://github.com/mainmain-rl/h8ber-mate/blob/main/INSTALLING.md#helm-chart).
Every value is described in [values.yaml](values.yaml).
