# Repository Guidelines

## Project Structure & Module Organization

- `backend/src/technocraft_backend/`: FastAPI, authentication, preprocessing, CDC worker, and Feast; `ml/` contains the anomaly engine.
- `backend/tests/`: pytest suites, including `tests/ml/`; `backend/db/bootstrap.sql` initializes schemas.
- `frontend/src/`: React/TypeScript `pages/`, `components/`, `hooks/`, and `lib/`; static assets live in `frontend/public/`.
- `data/`: official CSV inputs. `backend/notebooks/`, `artifacts/`, and `outputs/` hold benchmarks, engine results, and predictions.
- `docs/`: architecture, API, validation, decisions, and model reports. Root `compose.yaml` defines the local stack.

## Build, Test, and Development Commands

From the repository root:

- Copy `.env.example` to `.env` on first setup and configure credentials.
- `docker compose up -d --build --wait`: build and start the complete stack; console at `http://127.0.0.1:8080`.

From `backend/` (Python 3.12 and uv):

- `uv sync --frozen`: install locked dependencies.
- `uv run pytest -q -m 'not e2e'`: run non-E2E tests.
- `uv run ruff check src tests` and `uv run ruff format --check src tests`: check lint and formatting.

From `frontend/`:

- `npm install` then `npm run dev`: start Vite with API proxying.
- `npm run lint` and `npm run build`: check ESLint, compile TypeScript, and build assets.
- `npm run format`: apply Prettier.

## Coding Style & Naming Conventions

Use four-space Python indentation, snake_case functions/modules, PascalCase classes, and Ruff (Python 3.12, 100-character lines). Ruff excludes ML code, ML tests, and notebooks.

Use kebab-case frontend filenames and PascalCase React components. Prettier specifies two spaces, double quotes, no semicolons, and 80-character lines, with Tailwind class sorting. Use `@/` imports for frontend source paths.

## Testing Guidelines

Name pytest files `test_*.py` and functions `test_*`. No coverage threshold or frontend test runner is configured. Add regression coverage for changed behavior. Database tests require a disposable `TEST_DATABASE_URL` database named `technocraft_test*`; fixtures reset schemas. E2E tests require the local stack and an `E2E_DATABASE_URL` database named `technocraft_e2e*`; run `uv run pytest -q -m e2e`. Run ML tests with `uv run --with-requirements requirements-ml.txt pytest -q tests/ml`.

## Commit & Pull Request Guidelines

History mixes descriptive subjects and `feat:` prefixes; no strict convention is established. Use focused, imperative subjects. PRs should describe behavior changes, link relevant issues, list validation, and include screenshots for UI changes. Update relevant documentation.

## Security & Data Rules

Keep `.env` private. Preserve official CSVs and template row order; generate predictions deterministically without test hardcoding. Never expose card identifiers. Use operational anomaly terminology throughout the product. Compute dashboard metrics in the backend.
