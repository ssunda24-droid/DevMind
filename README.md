# DevMind

Monorepo for DevMind: a Next.js web app and a FastAPI backend.

## Repository layout

```
devmind/
├── apps/
│   └── web/          # Next.js + React + TypeScript + Tailwind CSS
├── services/
│   └── api/          # Python FastAPI backend
├── docs/             # Architecture notes
├── .env.example      # Reference for all environment variables
└── README.md
```

For design details and planned integrations, see [docs/architecture.md](docs/architecture.md).

## Prerequisites

- Node.js 20+ and npm
- Python 3.12+ and [uv](https://docs.astral.sh/uv/)

## Getting started

### Environment (optional)

The defaults work for local development. To change them:

```bash
cp .env.example services/api/.env        # keep the services/api section
cp .env.example apps/web/.env.local      # keep the apps/web section
```

### Backend (services/api)

```bash
cd services/api
uv sync                                          # install dependencies
uv run uvicorn devmind_api.main:app --reload     # http://localhost:8000
```

- Health check: http://localhost:8000/health
- Interactive API docs: http://localhost:8000/docs

To chat with a real AI instead of the built-in fake one, add these lines to
`services/api/.env` and restart the API:

```bash
LLM_PROVIDER=groq
GROQ_API_KEY=your-key                            # from https://console.groq.com
```

Tests and lint:

```bash
uv run pytest
uv run ruff check src tests
```

### Frontend (apps/web)

In a second terminal:

```bash
cd apps/web
npm install
npm run dev                                      # http://localhost:3000
```

The home page calls the API's `/health` endpoint and shows **API connected ✅**
or **API not reachable ❌**. The chat is at http://localhost:3000/chat.
Chats are saved in `services/api/devmind.db`; delete that file to start fresh.

Lint, type check and production build:

```bash
npm run lint
npm run typecheck
npm run build
```

### Continuous integration

GitHub Actions (`.github/workflows/ci.yml`) runs the backend and frontend
checks above on every push to `main` and on every pull request.

## Roadmap

- [x] Project structure
- [x] FastAPI app with `GET /health`
- [x] Backend tests
- [x] Next.js app
- [x] Frontend ↔ backend connectivity
- [x] AI chat (fake and Groq providers)
- [x] Saved conversations (SQLite)
- [ ] Integrations: agent engine, Elasticsearch, Redis, Firebase, Stripe
