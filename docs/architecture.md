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

Tables `conversations` and `messages` (SQLAlchemy, async), stored in the
database at `DATABASE_URL`: a SQLite file locally, PostgreSQL in production
(driver: asyncpg). Host-style addresses (`postgres://`, `postgresql://` with
`sslmode`/`channel_binding`) are translated for asyncpg in `Settings`. Times
are saved with their time zone (`TIMESTAMPTZ`); asyncpg refuses UTC-aware
times in columns without one. CI runs every test on both SQLite and
PostgreSQL (`pytest --postgres URL`), since SQLite accepts things PostgreSQL
refuses. `GET /conversations` lists chats, most recently used first;
`GET /conversations/{id}` returns the messages; `DELETE /conversations/{id}`
removes one.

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

## Answer stats

Every `/chat` answer saves one `answer_stats` row (`db/stats.py`): AI calls
(daily messages used), tool steps, waits for Groq, seconds, answer length, the
model, and how it ended (`done`, `stopped`, `error`, `limit`, `deleted`). The
row is saved even when the person presses Stop: the request is then being
cancelled, so the save runs in a shielded cancel scope. Rows outlive deleted
chats (no foreign key).

The question is stored only as a SHA-256 hash of its words in lower case, so
repeats can be counted without another copy of what people asked.
`python -m devmind_api.db.report` sums up the last days, including how many
new-chat questions were asked before word for word: the number that decides
whether an answer cache is worth building. Follow-ups are left out of that
count, since their meaning depends on the chat.

## Agent: GitHub code explorer

`/chat` runs a small agent loop of our own (`agents/loop.py`, no framework).
Everything we write to the AI (the system prompt in three sections, role,
tools and rules, and the notes the loop adds) is in `agents/prompts.py`.
The AI is offered tools (`agents/tools.py`) that read public GitHub
repositories through `integrations/github.py`: `list_files(repo, path)`,
`find_files(repo, name)`, `read_file(repo, path, start_line, find)`,
`grep_file(repo, path, text)` and,
only when `GITHUB_TOKEN` is set
(GitHub requires one for it), `search_code(repo, query)`. Search is kept to
the asked repository (`repo:`/`org:`/`user:` words are removed), and GitHub
allows about 10 searches a minute. Each round:

1. Ask the AI (each AI call uses one daily message; if none are left, the
   run stops with an error and nothing is saved).
2. If it answers in text, stream the text and stop.
3. If it asks for tools, run them, stream a `step` event (e.g.
   `📄 Reading owner/repo/README.md`), add the results to the conversation,
   and go back to 1.

After `AGENT_MAX_STEPS` rounds the AI is asked once more without tools, so it
must answer (it is also told so in a note). Tool mistakes (unknown tool, bad
inputs, missing file, or a tool call Groq itself rejects) go back to the AI so
it can correct itself.

Groq's free plan allows 8,000 tokens a minute, and every AI call re-sends the
whole conversation, so the agent keeps it small:

- `read_file` returns 80 lines (at most 4,000 characters) at a time; its
  `find` input jumps to the first line containing some text, so a function in
  a long file takes one step instead of many pages. When `find` lands on a
  Python `def`/`class` whose parameters and docstring are longer than 20
  lines (FastAPI documents each parameter inline), Python's `ast` parser
  locates where the code starts: the header is summarized in one line
  (names and defaults) and the code is shown. Other files, short headers and
  code that doesn't parse are shown as usual.
- `grep_file` returns every line of a file that contains some text (at most
  40, each cut to 200 characters), e.g. all of a file's imports in one step.
  Its matching lines are cited, nearby matches grouped into one range, unless
  they are scattered (more than 5 groups): then they are only a map.
  When a match in a Python file is a `def`/`class` line, its result suggests
  `read_file` with `find` (which skips long headers) rather than paging.
- `find_files` gets the repository's whole file list in one request
  (`git/trees/HEAD?recursive=1`) and returns the paths containing some text,
  any case: file-name matches first, then shallower paths, at most 30. It
  goes straight to a deep file (e.g. `core/config.py`) instead of listing
  folder after folder, and needs no token. It isn't cited (names, not code).
- Search results are short: 5 files with one snippet each. GitHub's code
  search doesn't cover every repository (new or small ones are often not
  indexed): then every search finds nothing. So an empty result says the code
  may still be there and suggests `find_files`; a second empty search in the
  same answer says to stop searching that repository.
- Before each call, long tool results older than the newest two are replaced
  by a short note (`compact` in `loop.py`); the AI can call the tool again.
- When Groq says it is busy for 60 s or less, the loop waits and tries again,
  up to 3 times per step.

Only the final text and its sources are saved; steps are shown live only.

## Planned integrations

Each integration will be a module under `services/api/src/devmind_api/integrations/`
behind a small interface, injected with FastAPI `Depends`, and configured
through new settings fields. Existing routes won't need to change.

| Integration              | Purpose                          |
|--------------------------|----------------------------------|
| Elasticsearch            | Search / retrieval               |
| Redis                    | Caching, queues, rate limiting   |
| Firebase                 | Authentication                   |
| Stripe                   | Billing                          |
