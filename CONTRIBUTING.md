# Contributing to h8ber-mate

Contributions are welcome! This guide covers the development setup, the checks a pull request must pass, and how branches and pull requests are named. Security problems are not reported in issues: see [SECURITY.md](SECURITY.md).

## Development setup

### Prerequisites

- Python 3.13+
- Node.js 22+
- [uv](https://docs.astral.sh/uv/) (Python package manager)
- [pre-commit](https://pre-commit.com/)
- Access to a Kubernetes cluster (for testing against real deployments)

The versions are pinned in `.mise.toml`: with [mise](https://mise.jdx.dev/), `mise install` installs them all.

### Backend

```bash
cd backend
uv sync --group dev
ENVIRONMENT=development uv run python main.py   # sign in as admin@h8ber-mate.local / admin
# API at http://localhost:8000
# Swagger docs at http://localhost:8000/api/docs
```

The backend uses your current kubeconfig context when it runs outside a cluster. Without `DB_TYPE` it uses SQLite at `./data/h8ber-mate.db`. See [CONFIGURATION.md](CONFIGURATION.md) for the other settings.

### Frontend

```bash
cd frontend
npm install
npm run dev
# UI at http://localhost:5173
```

### Docker image

```bash
docker build -t h8ber-mate:dev .
```

## Checks

Run these before you open a pull request. CI runs the same ones.

```bash
# Formatting and lint hooks (ruff, YAML, whitespace)
pre-commit install
pre-commit run --all-files

# Backend lint and tests
cd backend
uv run ruff check .
uv run pytest --cov=src

# Frontend lint, type-check and build
cd frontend
npm run lint
npm test
npm run build
```

To also run the PostgreSQL variant of the database tests, set `TEST_POSTGRES_URL`, for example `postgresql+asyncpg://h8ber-mate:h8ber-mate@localhost:5432/h8ber-mate`.

New code needs unit tests: coverage is checked on every pull request.

### End-to-end tests

CI deploys the image to a [kind](https://kind.sigs.k8s.io/) cluster with `e2e/deploy.sh`, then runs `pytest e2e` against it. To run them locally:

```bash
kind create cluster --name h8ber-e2e --config e2e/kind-config.yaml
docker build -t h8ber-mate:e2e .
e2e/deploy.sh h8ber-mate:e2e h8ber-e2e
kubectl -n h8ber-mate port-forward svc/h8ber-mate 8000:80 &
E2E_API_URL=http://localhost:8000 uv run --no-project --with pytest --with requests pytest e2e -v
```

## Workflow

1. Clone the repository
2. Create a feature branch (`git checkout -b dev-feature/amazing-feature`)
3. Commit your changes (`git commit -m 'feat: some amazing feature'`)
4. Push the branch (`git push origin dev-feature/amazing-feature`)
5. Open a pull request and fill in the template

### Pull request titles

Pull request titles must follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/): the squash-merge title becomes the changelog entry and decides the next version.

| Prefix | Release |
|--------|---------|
| `feat!:` or a `BREAKING CHANGE:` footer | major |
| `feat:` | minor |
| `fix:`, `perf:`, `refactor:`, `revert:` | patch |
| `chore:`, `ci:`, `docs:`, `test:`, `build:` | none on their own |

### Dev images

Pushing a branch named `dev-*` publishes a preview image tagged with the branch name, e.g. `dev-my-fix` → `ghcr.io/mainmain-rl/h8ber-mate:dev-my-fix`. Dev images are for testing only, never an official release.

## Releases

Releases are automated. See [RELEASING.md](RELEASING.md).
