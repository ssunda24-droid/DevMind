# DevMind Architecture

## Overview

DevMind is a monorepo with independently runnable apps and services.
Each one owns its own tooling and dependencies; there is no root build
orchestrator yet.

```
Browser ──► apps/web (Next.js, :3000) ──HTTP/JSON──► services/api (FastAPI, :8000)
```

| Path           | Stack                                   | Responsibility                    |
|----------------|-----------------------------------------|-----------------------------------|
| `apps/web`     | Next.js, React, TypeScript, Tailwind CSS | User interface                    |
| `services/api` | Python, FastAPI, uv                     | HTTP API, business logic          |
| `docs`         | Markdown                                | Architecture and decision records |

## Conventions

- **Configuration** comes from environment variables only. The root
  `.env.example` documents every variable; each app keeps its own local env
  file.
- **Frontend → backend**: the browser calls the API at `NEXT_PUBLIC_API_URL`.
  The API allows browser origins listed in `CORS_ORIGINS`.
- **Backend layout** (planned):
  - `app/main.py`: `create_app()` factory
  - `app/core/config.py`: settings, all loaded in one place
  - `app/api/routes/`: one module per route group
  - `app/integrations/`: external systems (added later)
- **Health**: `GET /health` is liveness only and has no dependencies.
  Dependency checks will go on a separate readiness endpoint
  (`/health/ready`).

## AI chat

`POST /chat` takes `{conversation_id, content}` (no id starts a new chat) and
streams the reply as one JSON object per line: many `text` events, then
`done` with the conversation's id (or `error` if it breaks partway). Failures
before any text use a normal error status (429, 413, 502).

The server owns the history: it loads the last 10 messages from the database
for the AI, and saves the question and answer together only once the answer is
complete, so a failed reply saves nothing.

The route depends only on the `LLMProvider` protocol in
`app/integrations/llm/base.py`. `factory.py` picks the provider from
`LLM_PROVIDER`: `fake` (default, offline) or `groq`.

## Saved conversations

Tables `conversations` and `messages` (SQLAlchemy, async), stored in SQLite
(`DATABASE_URL`). `GET /conversations` lists them, most recently used first;
`GET /conversations/{id}` returns the messages; `DELETE /conversations/{id}`
removes one. Switching to PostgreSQL is mostly a `DATABASE_URL` change plus a
driver, but schema changes will need migrations (e.g. Alembic) first.

Schema changes go through Alembic migrations
(`services/api/src/devmind_api/migrations/versions/`), which the API applies
on startup.

## Logins

The browser signs in with Google through Firebase Auth and sends the Firebase
ID token as `Authorization: Bearer <token>`. The API checks it itself
(`integrations/auth/firebase.py`, using PyJWT): RS256 signature by one of
Google's published keys (cached for the time Google allows), `aud`/`iss` equal
to our project, `exp` in the future, `iat`/`auth_time` in the past, non-empty
`sub`. The `sub` (Firebase uid) is the user's id, stored as
`conversations.owner_id`. Every chat route requires a valid token and only
touches the caller's chats; others' chats return 404.

## Daily message allowance

Each person may send `DAILY_MESSAGE_LIMIT` chat messages per UTC day
(default 30), so no one can use up the shared AI quota. The count lives in the
`daily_usage` table (one row per person per day). `/chat` uses one message in a
single upsert that only increments while below the limit, so simultaneous
requests can't exceed it; at the limit it returns 429 without calling the AI.
Every attempt counts, including failed ones. `GET /usage` returns
`{used, limit}` for the page.

## Planned integrations

Each integration will be a module under `services/api/app/integrations/`
behind a small interface, injected with FastAPI `Depends`, and configured
through new settings fields. Existing routes won't need to change.

| Integration              | Purpose                          |
|--------------------------|----------------------------------|
| Agent engine             | May become `services/agent-engine` |
| Elasticsearch            | Search / retrieval               |
| Redis                    | Caching, queues, rate limiting   |
| Firebase                 | Authentication                   |
| Stripe                   | Billing                          |
