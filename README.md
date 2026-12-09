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

> Day 1 status: the project structure is in place. The setup steps for the
> web app and the API will be added here as each part is implemented.

### Environment

```bash
cp .env.example services/api/.env        # keep the services/api section
cp .env.example apps/web/.env.local      # keep the apps/web section
```

### Backend (services/api)

_Coming next._

### Frontend (apps/web)

_Coming next._

## Roadmap

- [x] Project structure
- [ ] FastAPI app with `GET /health`
- [ ] Backend tests
- [ ] Next.js app
- [ ] Frontend ↔ backend connectivity
- [ ] Integrations: LLM providers, agent engine, Elasticsearch, Redis, Firebase, Stripe
