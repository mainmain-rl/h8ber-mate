# Releasing h8ber-mate

Releases are automated with [Release Please](https://github.com/googleapis/release-please) and the `release` workflow, with a tested release candidate and a manual approval before the real tag is created. Versions come from the conventional commit titles merged into `main`: `fix:` → patch, `feat:` → minor, `feat!:` / `BREAKING CHANGE:` → major; `perf:`, `refactor:`, `revert:` → patch; `ci:`, `chore:`, `docs:`, `test:`, `build:` do not trigger a release on their own.

```
release PR merged ─▶ tests ─▶ candidate X.Y.Z-rc.N ─▶ e2e (kind, amd64 + arm64) ─▶ pre-release vX.Y.Z-rc.N ─▶ ⏸ approval ─▶ X.Y.Z / X.Y / latest + tag vX.Y.Z + GitHub Release
```

## Steps

1. **Release PR:** on every push to `main`, Release Please keeps a PR `chore(main): release X.Y.Z` up to date (version + `CHANGELOG.md`). Merge it when you want to release. To force a version, set `release-as` in `release-please-config.json` (and remove it after the release).
2. **Candidate:** the merge starts the `release` workflow: lint and unit tests, image `X.Y.Z-rc.N` (Trivy scan, SBOM, provenance; the image already reports `X.Y.Z` on `/api/health`), Kubernetes end-to-end tests on that exact image digest (kind, amd64 + arm64), then a GitHub **pre-release** `vX.Y.Z-rc.N`.
3. **Approve:** the `promote` job waits for a reviewer of the `production` environment (Actions → the run → *Review deployments*). You can deploy `ghcr.io/mainmain-rl/h8ber-mate:X.Y.Z-rc.N` and try it first. Rejecting stops the release; the next push to `main` builds a new candidate (`rc.N+1`).
4. **Promotion:** on approval, the **same image digest** is retagged `X.Y.Z`, `X.Y` and `latest` (no rebuild), tag `vX.Y.Z` and its GitHub Release (notes from `CHANGELOG.md`) are created, and the release PR is labelled `autorelease: tagged`.

## One-time setup

You need an environment `production` with at least one required reviewer and deployments limited to `main` (the workflow refuses to release otherwise), and a `RELEASE_PLEASE_TOKEN` secret (fine-grained PAT or GitHub App token with Contents + Pull requests read/write) so the release PR triggers the CI checks.

## Manual fallback

Pushing a tag `vX.Y.Z` (or `vX.Y.Z-suffix` for a pre-release) still runs `tagged-image-publisher`, which tests, builds, publishes and creates the GitHub Release. Tags created by the `release` workflow use the default token and do not trigger it.
