# DevMind

Monorepo: Next.js web app (`apps/web`) + Python FastAPI backend (`services/api`).
Design notes: `docs/architecture.md`.

## Commands

Backend (run from `services/api`):
- Install: `uv sync`
- Run: `uv run uvicorn devmind_api.main:app --reload` (port 8000)
- Test: `uv run pytest` (SQLite). Also on PostgreSQL, like production and CI:
  `uv run pytest --postgres postgresql+asyncpg://user:pw@host/db` (the
  database is emptied before every test: never point it at real data)
- Lint/format: `uv run ruff check src tests evals` and `uv run ruff format src tests evals`
- Agent evals (real Groq + GitHub, uses quota; not in CI):
  `uv run python -m evals.run [--only <case> ...]`. Cases with hand-checked
  facts live in `evals/cases.py`; check facts that last, never line numbers.
  On macOS, prefix `caffeinate -i` so the Mac doesn't sleep mid-run (a full
  run takes about 5 minutes; sleep pauses it without any error).
- Usage report (answer costs, outcomes, repeated questions):
  `uv run python -m devmind_api.db.report [--days 7]`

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
  by Alembic migrations in `migrations/versions/` (the API runs
  `alembic upgrade head` on startup). After changing `models.py`, add a
  migration: `uv run alembic revision --autogenerate -m "..."`, then review it
  (SQLite needs batch mode; it is on). `tests/test_migrations.py` fails if
  models and migrations disagree.
- Logins: Firebase ID tokens, checked in `integrations/auth/firebase.py`
  (follows Firebase's third-party JWT rules). Protected routes take
  `user: CurrentUserDep` (`core/auth.py`) and must filter by
  `owner_id == user.id`; someone else's item returns 404, not 403.
  `FIREBASE_PROJECT_ID` is required or the API won't start.
- Each `/chat` call uses one of the person's daily messages (`db/usage.py`,
  `DAILY_MESSAGE_LIMIT`) before the AI is called. With the agent, every
  AI call in the loop uses one. Every answer, also failed or stopped ones,
  saves an `answer_stats` row (`db/stats.py`); the question is kept only as
  a hash.
- The agent lives in `agents/`: `prompts.py` (every text sent to the AI:
  system prompt and loop notes; after changing one, run the evals), `loop.py`
  (`run_agent`, our own loop, at most
  `AGENT_MAX_STEPS` tool rounds) and `tools.py` (tools built from Pydantic
  input models). Tool errors are returned to the AI as text, not raised.
  Tests use `tests/scripted.py` (a scripted AI and a pretend GitHub); they
  must never call the real GitHub.
- After `alembic revision --autogenerate`, run `uv run ruff check --fix` on the
  new migration (the template uses older import styles).
- Tests use the `client` and `settings` fixtures in `tests/conftest.py`; tests must
  not read a local `.env` (pass `_env_file=None`). Each test gets its own
  temporary database. `client` is signed in as Alice (`sign_in_as` switches
  user); `tests/test_auth.py` tests the real token check with its own keys.

## Frontend conventions

- Next.js 16 App Router; read `apps/web/AGENTS.md` before writing Next.js code
  (this version differs from older Next.js; docs are in `node_modules/next/dist/docs/`).
- All API calls go through `src/lib/api.ts`; its types mirror the backend's
  Pydantic response models. `callApi` adds the signed-in user's Firebase ID
  token; `SignInGate` shows the sign-in screen and resets its children when
  the user changes.
- Browser-exposed config must use the `NEXT_PUBLIC_` prefix.

## Rules

- Never commit secrets. Real values go in `.env` / `.env.local` (git-ignored);
  document every variable with a placeholder in the root `.env.example`.
- Not integrated yet (don't add without agreement): Firebase beyond Auth, Elasticsearch,
  Redis, Stripe, LLM providers other than Groq.
