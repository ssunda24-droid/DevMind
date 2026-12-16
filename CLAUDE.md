# DevMind

Monorepo: Next.js web app (`apps/web`) + Python FastAPI backend (`services/api`).
Design notes: `docs/architecture.md`.

## Commands

Backend (run from `services/api`):
- Install: `uv sync`
- Run: `uv run uvicorn devmind_api.main:app --reload` (port 8000)
- Test: `uv run pytest`
- Lint/format: `uv run ruff check src tests` and `uv run ruff format src tests`

Frontend (run from `apps/web`):
- Install: `npm install`
- Run: `npm run dev` (port 3000)
- Lint / types / build: `npm run lint`, `npm run typecheck`, `npm run build`
  (`typecheck` runs `next typegen` first: types like `LayoutProps` are generated)

CI (`.github/workflows/ci.yml`) runs all of the above checks on every push and PR.

## Backend conventions

- Package lives in `services/api/src/devmind_api/` (src layout, installed by uv).
- `main.py` only assembles the app in `create_app(settings=None)`; routes live in
  `api/routes/<area>.py` as an `APIRouter` named `router`.
- All configuration goes through `core/config.py` (`Settings`, pydantic-settings).
  Routes get it with `Depends(get_settings)`; never read `os.environ` directly.
- `GET /health` is liveness only: it must not call databases or other services.
- AI providers live in `integrations/llm/` behind the `LLMProvider` protocol
  (`base.py`); `factory.py` picks one from `LLM_PROVIDER` (`fake` or `groq`).
  Tests must never call a real provider.
- Chats are saved with SQLAlchemy (async) in `db/`: `database.py` (sessions,
  `SessionDep`), `models.py` (tables). The database is chosen by `DATABASE_URL`
  (SQLite file `services/api/devmind.db` locally). Tables are created at startup
  with `create_all`, which never alters existing tables: changing a column needs
  a migration (not set up yet) or deleting the local `devmind.db`.
- Tests use the `client` and `settings` fixtures in `tests/conftest.py`; tests must
  not read a local `.env` (pass `_env_file=None`). Each test gets its own
  temporary database.

## Frontend conventions

- Next.js 16 App Router; read `apps/web/AGENTS.md` before writing Next.js code
  (this version differs from older Next.js; docs are in `node_modules/next/dist/docs/`).
- All API calls go through `src/lib/api.ts`; its types mirror the backend's
  Pydantic response models.
- Browser-exposed config must use the `NEXT_PUBLIC_` prefix.

## Rules

- Never commit secrets. Real values go in `.env` / `.env.local` (git-ignored);
  document every variable with a placeholder in the root `.env.example`.
- Not integrated yet (don't add without agreement): Firebase, Elasticsearch,
  Redis, Stripe, LLM providers other than Groq.
