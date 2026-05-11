# Project Architecture Blueprint (Stack-Agnostic)

> **Purpose.** Hand this file to your coding agent at the start of any new
> project. The agent must scaffold the repo using the **structure**, **DevOps
> contract**, and **operational patterns** described here — regardless of which
> language or framework is chosen for the frontend or backend.
>
> This document defines **shape and rules**, not stack. Concrete examples (Next.js,
> NestJS, FastAPI, Laravel, Django, Go, etc.) appear only as illustrations of how
> a given rule maps onto a stack. The agent must always pick whichever stack the
> user asks for and apply the rules to it.
>
> **Golden rule:** if there is ever a conflict between a stack's idiomatic layout
> and a rule in this document, follow this document. Consistency across projects
> is the point.

---

## 1. The repo shape (mandatory)

A single git repo containing **everything**: frontend, backend(s), shared
contracts, infra, deploy scripts, docs.

```
<repo-root>/
├── apps/
│   ├── frontend/        # Web UI (any framework)
│   ├── api/             # Primary backend (any language)
│   └── <other-svc>/     # Optional extra services (workers, ML, etc.)
├── packages/
│   └── contracts/       # Shared schemas / API types between FE & BE
├── deploy/
│   ├── nginx/           # Reverse-proxy site files (or equivalent)
│   ├── scripts/
│   │   └── deploy.sh    # Runs ON THE SERVER, idempotent
│   └── README.md        # Ops runbook
├── infra/               # Optional: terraform / pulumi / ansible
├── docs/                # Design docs, API references, user guides
├── .github/workflows/
│   ├── ci.yml           # Lint, typecheck, tests, build (per service)
│   └── deploy.yml       # Build images → registry → SSH deploy → smoke test
├── docker-compose.yml         # Local dev stack (build from source)
├── docker-compose.prod.yml    # Production stack (pre-built images)
├── .env.example               # Documented; checked in
├── .dockerignore              # Aggressive
├── .gitignore
├── README.md                  # Getting started
└── <toolchain manifests>      # package.json/pnpm-workspace.yaml, OR
                               # composer.json, OR pyproject.toml, etc.
```

**Non-negotiable rules about the shape:**

- One repo, many apps. Don't split into multiple repos unless the user asks.
- Frontend and backend live as **siblings under `apps/`**, never nested.
- Shared cross-language artifacts (API schemas, generated clients, OpenAPI specs,
  protobufs) live in `packages/contracts`. Both apps consume from there.
- All long-running services are containerized. No "run on the host" services.
- Local dev stack is brought up with **one command**: `docker compose up`.

---

## 2. Stack neutrality

This blueprint never assumes a specific framework. The agent picks the stack
based on what the user asks. The structure stays the same.

| Slot              | Examples (pick what the user wants)                       |
| ----------------- | --------------------------------------------------------- |
| Frontend          | Next.js, Nuxt, SvelteKit, Remix, Vite SPA, Astro, plain HTML |
| Backend API       | NestJS, Express, Fastify, Laravel, Django, FastAPI, Flask, Go (chi/echo), Rails, ASP.NET, Spring Boot |
| Worker / job svc  | BullMQ (Node), Celery (Py), Sidekiq (Ruby), Laravel queues, custom |
| Database          | Postgres (default), MySQL, MariaDB, MongoDB                |
| Cache / broker    | Redis (default), RabbitMQ                                  |
| Auth              | JWT, session+cookie, OAuth2, OIDC                          |
| Migrations        | Prisma, Knex, Alembic, Laravel migrations, Flyway, Goose, etc. |
| ORM / data layer  | Whatever is idiomatic for the chosen stack                 |

The **rules in §3–§14 apply equally** whether the agent is scaffolding a Laravel
+ Vue project, a Django + Next.js project, a Go + SvelteKit project, etc.

---

## 3. Frontend slot (`apps/frontend/`)

Whatever framework is chosen, the frontend must:

- Have its **own** `Dockerfile` that produces a minimal runtime image (no source
  tree, no dev deps, no build tooling).
- Read the API base URL from a **build-time env var** (e.g. `NEXT_PUBLIC_API_BASE_URL`,
  `VITE_API_BASE_URL`, `PUBLIC_API_BASE_URL`). Document loudly in `.env.example`
  that changes require a rebuild.
- Expose a single HTTP port (default `3000`) and answer `GET /` for the
  container healthcheck.
- Organize source into clear top-level folders inside the framework's chosen
  layout: `components/`, `features/` (or `routes/`/`pages/`), `lib/` (API client,
  utilities), `hooks/`/`composables/`, `services/`, `stores/`, `styles/`, `types/`,
  `i18n/` if multilingual.
- Import shared types/schemas from `packages/contracts` rather than redefining them.

If the framework supports a "standalone" / self-contained build output, use it
(e.g. Next.js `output: 'standalone'`, SvelteKit `adapter-node`).

---

## 4. Backend slot (`apps/api/`)

Whatever language/framework is chosen, the backend must:

- Have its **own** `Dockerfile` (multi-stage if compiled/built; single-stage is
  fine for interpreted languages with a small image base).
- Expose a single HTTP port (commonly `3001`/`8000`/`8080`) and serve a
  `GET /health` endpoint that returns `200` only when the app + its critical
  dependencies (DB, cache) are reachable. The Docker `HEALTHCHECK` and the
  reverse proxy probe both use this.
- Read **all** configuration from environment variables. No hard-coded secrets,
  hosts, or credentials. Provide a `.env.example` documenting every var.
- Run database migrations **at container start** in production (see §10), never
  manually after the fact, and never `migrate dev`-style commands in prod.
- Configure **CORS in the app**, not in the reverse proxy (avoid duplicate
  headers). Allowed origins are env-driven (e.g. `CORS_ALLOWED_ORIGINS=` comma-
  separated).
- Emit **structured logs** to stdout (JSON preferred) so they're picked up by
  `docker logs` and any aggregator.
- Apply **rate limiting** to authentication and other sensitive routes inside
  the app; the reverse proxy can add a second layer.
- Organize code by **bounded context / feature module**, not by technical layer
  alone. Each module owns its routes/controllers, services, DTOs/validators,
  and data access.

Examples of how this maps:

- **NestJS:** one Nest module per domain; `main.ts` handles bootstrap, CORS,
  global pipes, Swagger; `health.controller.ts` for `/health`.
- **Laravel:** routes in `routes/api.php`, controllers under `app/Http/Controllers`,
  request validation in `app/Http/Requests`, jobs in `app/Jobs`, migrations in
  `database/migrations`. Health route registered explicitly. CORS via
  `config/cors.php`.
- **Django/DRF:** one app per bounded context, `urls.py` per app, serializers,
  middleware for CORS (`django-cors-headers`), management command or healthcheck
  view for `/health`.
- **FastAPI:** routers per domain, Pydantic schemas, dependency-injected DB
  session, `@app.get("/health")`.
- **Go:** package per domain, `cmd/api/main.go` for bootstrap, chi/echo router,
  `/health` handler, `migrate` CLI invoked at startup.

The **shape of what the container exposes** is identical across all of them:
one HTTP port, `/health`, env-driven config, structured logs, migrations on boot.

---

## 5. Extra services (`apps/<svc>/`) — the "sidecar service" template

`apps/api` is **only for the application's transactional API and business
logic** (CRUD, auth, orchestration, persistence). Anything that is a separate
*capability* — AI / RAG, ML inference, optimization, video transcoding, OCR,
search indexing, scheduled jobs, heavyweight workers — is a **separate service**
in its own folder under `apps/`, never mixed into `apps/api`.

The agent must treat this as a **template**: every time a new capability of this
shape comes up, it gets scaffolded the same way.

### 5.1 When to make it a separate service (rule of thumb)

Make it a separate `apps/<svc>/` if **any** of these is true:

- It uses a fundamentally different runtime/toolchain (e.g. Python for
  ML/RAG when the API is Node/PHP/Go).
- It has **heavy dependencies** that would bloat the API image (PyTorch,
  transformers, FAISS, OpenCV, Chromium, OR-Tools, ffmpeg, Tesseract).
- It has a **different scaling profile** (GPU, more RAM, slower cold starts,
  long-running requests).
- It manages **its own state** that the API shouldn't own (a vector store,
  an index, a model cache, a queue).
- It could plausibly be **reused by another API** in the future.

Otherwise, keep it inside `apps/api` as a module. Don't manufacture services.

### 5.2 The contract: how `api` talks to `<svc>`

Always the same pattern:

- Communication is **HTTP (or gRPC)** over the **internal Docker network**,
  service-to-service by container name (`http://<project>_<svc>:<port>`).
- The service is **never called directly by the browser** unless the user
  explicitly wants that. The frontend always goes through `apps/api`, which
  proxies/orchestrates calls to the service. This keeps auth, rate limiting,
  and audit logging in one place.
- The service exposes a **small, versioned HTTP API** documented by an
  OpenAPI spec checked into `packages/contracts/<svc>.openapi.yaml`. The
  API consumes a generated client from that spec.
- The service is **stateless w.r.t. requests** (or owns its own state cleanly
  via a mounted volume / its own DB). It must be safe to kill and restart.
- If the work is long-running (>~10 s), the service exposes a **job API**
  (`POST /jobs` → `202 + job_id`, `GET /jobs/:id`) instead of blocking.
  Heavy work runs out-of-band (its own worker loop or a queue).

### 5.3 What every extra service must have

Same baseline as the backend (§4) plus a couple of additions:

- Own `Dockerfile`, own runtime port, own `GET /health` endpoint.
- All config from env vars; documented in root `.env.example` under a
  `# <SVC>` section (e.g. `# RAG`, `# OPTIMIZER`).
- Structured logs to stdout.
- Joins `<project>_internal` network. Joins `server_app_network` **only** if
  it must be publicly reachable (rare; prefer routing through the API).
- Listed in both `docker-compose.yml` (local, build context) and
  `docker-compose.prod.yml` (image from registry).
- Built and pushed by `.github/workflows/deploy.yml` exactly like the API.
- Healthchecked the same way; deploy script waits for it before declaring
  success.
- Resource limits set in prod compose (`deploy.resources.limits.memory` and,
  for ML, GPU reservations if applicable).
- A short `README.md` inside `apps/<svc>/` explaining what it does, its API,
  its env vars, and how to run it standalone.

### 5.4 Folder template — `apps/<svc>/`

```
apps/<svc>/
├── Dockerfile
├── README.md                # what it does, API, env vars, how to run
├── <entrypoint>             # e.g. main.py, server.go, index.ts, app.php
├── <dep manifest>           # requirements.txt / pyproject.toml / package.json / go.mod / composer.json
├── src/                     # source (organize by feature)
├── tests/
└── data/                    # persistent state mounted as a volume in prod
                             # (vector index, model cache, etc.) — gitignored
```

### 5.5 Concrete templates

The agent picks one of these as the **starting skeleton** for a new extra
service. All of them follow §5.2 and §5.3.

#### a) RAG service (`apps/rag/`) — the example the user asked about

A Python FastAPI service that owns: document ingestion, chunking, embeddings,
a vector store, and a `/query` endpoint that returns retrieved context
(optionally with a generated answer).

**Recommended endpoints:**

```
GET  /health
POST /documents              # upload/ingest a document (file or URL or text)
                             # → 202 + job_id  (ingestion is async)
GET  /documents              # list / filter
GET  /documents/:id
DELETE /documents/:id

POST /query                  # { "question": "...", "top_k": 5, "filters": {...} }
                             # → { "chunks": [...], "answer": "..." (optional) }
GET  /jobs/:id               # ingestion job status
```

**Why these endpoints:** the API never needs to know how chunking, embeddings,
or the vector store work. It just calls `POST /query` (and optionally
`POST /documents` when a user uploads something). Swap the embedding model or
vector DB without touching the API.

**Recommended internals (not enforced — pick per project):**

- FastAPI + uvicorn, Python 3.11-slim base.
- Embeddings: a hosted API (OpenAI / Voyage / Cohere) **or** a local model
  (sentence-transformers). Choose via env var.
- Vector store: **Qdrant** or **pgvector** by default (both run as their own
  container; declare them in compose under the `<project>_internal` network).
  Avoid in-process FAISS in production — you lose the index on restart.
- Generation (if doing full RAG, not just retrieval): an LLM call, configured
  by env var. Keep the *retrieval* and *generation* steps separable so the API
  can do retrieval-only when it wants to compose its own prompt.
- Background ingestion: a simple worker loop (or Celery/RQ/arq) reading from a
  Redis queue. Reuse the project's `redis` container.
- Persist the model cache and any local index to a named volume
  (`<project>_rag_data`) so restarts don't re-download/re-embed everything.

**Compose entries (sketch):**

```yaml
# docker-compose.yml (local)
rag:
  build: { context: ., dockerfile: apps/rag/Dockerfile }
  env_file: .env
  ports: ["8001:8001"]                  # only published in dev for poking
  depends_on:
    qdrant: { condition: service_started }
    redis:  { condition: service_healthy }
  healthcheck:
    test: ["CMD", "wget", "-qO-", "http://localhost:8001/health"]
  volumes:
    - rag_data:/app/data

qdrant:
  image: qdrant/qdrant:latest
  volumes: [qdrant_data:/qdrant/storage]
  healthcheck:
    test: ["CMD-SHELL", "wget -qO- http://localhost:6333/readyz || exit 1"]

volumes:
  rag_data:
  qdrant_data:
```

In `docker-compose.prod.yml` the `rag` service uses `${RAG_IMAGE}` from the
registry, joins `<project>_internal` only (the API talks to it; it isn't
publicly exposed), and gets memory/GPU limits.

**API integration:** `apps/api` adds a thin client module (`src/rag/`) that
calls `POST http://<project>_rag:8001/query` and exposes a higher-level
endpoint to the frontend (e.g. `POST /api/ask`). The frontend never talks to
`rag` directly.

#### b) ML inference service (`apps/ml/`)

Same shape as RAG. Endpoints are usually `POST /predict` (sync, fast model)
or `POST /jobs` + `GET /jobs/:id` (slow model). Mount the model file from a
named volume; bake the model into the image only if it's small (<200 MB).

#### c) Optimizer / solver (`apps/optimizer/`)

Same shape. `POST /solve` with a problem payload, returns a solution or a
job id. Pure CPU work; cap memory generously.

#### d) Worker / scheduler (`apps/worker/`)

No HTTP surface (other than `/health` for liveness). Reads jobs from Redis /
RabbitMQ / a DB queue. Same Docker contract; healthcheck verifies the worker
is consuming from the queue (e.g. by touching a heartbeat key).

### 5.6 Anti-patterns the agent must avoid

- ❌ Mixing AI/ML deps into `apps/api/` because "it's just a few endpoints."
- ❌ Letting the frontend call the extra service directly when the API should
  be in the loop (auth, rate limiting, audit, billing all live in the API).
- ❌ Storing the vector index / model cache inside the container's writable
  layer (lost on restart). Always a named volume.
- ❌ Returning streamed/multi-minute responses from a sync endpoint instead of
  a job API.
- ❌ Hardcoding model names, embedding providers, or vector DB hosts. All env-
  driven so swapping is a config change, not a code change.

---

## 6. Shared contracts (`packages/contracts/`)

The single source of truth for anything **shared between frontend and backend**:

- API request/response shapes
- Enums and status codes
- Validation schemas (when both sides validate)
- Generated OpenAPI / GraphQL / protobuf clients

Pick a contract format that matches the stacks:

- Both sides TS → a TS package (`packages/contracts/index.ts`) consumed via
  workspace protocol.
- Mixed languages → an **OpenAPI** or **JSON Schema** spec checked in at
  `packages/contracts/openapi.yaml`, with generated clients per language
  produced in CI (or committed alongside).
- High-perf / RPC → **protobuf** definitions, `.proto` files in
  `packages/contracts/proto/`, generated stubs per language.

Whichever you pick, no copy-paste of types between `apps/frontend` and `apps/api`.

---

## 7. Docker (mandatory)

### 7.1 Local dev — `docker-compose.yml`

Brings up the database, cache, and any first-party services with **build
contexts** (not pre-built images). Wait-for-healthy via
`depends_on.condition: service_healthy`.

```yaml
services:
  postgres:                      # or mysql, mongo, etc.
    image: postgres:16-alpine
    ports: ["5433:5432"]         # non-default host port to avoid conflicts
    environment:
      POSTGRES_USER: ${POSTGRES_USER:-app}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:-app}
      POSTGRES_DB: ${POSTGRES_DB:-app_dev}
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER:-app}"]
      interval: 5s
      timeout: 5s
      retries: 5
    volumes: [postgres_data:/var/lib/postgresql/data]

  redis:
    image: redis:7-alpine
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 5s
      timeout: 5s
      retries: 5

  api:
    build: { context: ., dockerfile: apps/api/Dockerfile }
    env_file: .env
    ports: ["3001:3001"]         # or 8000, 8080 — whatever your stack uses
    depends_on:
      postgres: { condition: service_healthy }
      redis:    { condition: service_healthy }
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:3001/health"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 15s

  # Add frontend, workers, etc. with the same conventions.

volumes:
  postgres_data:
```

### 7.2 Production — `docker-compose.prod.yml`

- Uses **pre-built images** from a registry (`${API_IMAGE}` etc., env-substituted).
- **Two networks:**
  - `<project>_internal` — private; DB, cache, all app services join it.
  - `server_app_network` (or equivalent) — **external**, owned by the reverse-
    proxy stack; only services that need to be reached by the proxy join it.
- Per-service `deploy.resources.limits.memory`.
- `restart: unless-stopped` everywhere.
- Named volumes for stateful data.
- DB and cache are **not** published on host ports.

### 7.3 Dockerfile patterns

The agent picks the right pattern for the stack, but every Dockerfile must:

- **Pin the base image major version** (`node:20-alpine`, `python:3.11-slim`,
  `php:8.3-fpm-alpine`, `golang:1.22-alpine` → distroless/scratch, etc.).
- Use **multi-stage builds** for compiled or built artifacts (TS, Go, Rust, Java,
  Vite/Next builds) so the runtime image carries only what it needs.
- Run as a **non-root user** in the runtime stage.
- Use **`tini`** (or the framework's equivalent) as PID 1 for languages where
  signal handling and zombie reaping matter (Node, Python).
- Define a **`HEALTHCHECK`** that hits the app's `/health` endpoint.
- Install only runtime OS deps in the final stage (`apk add --no-cache`,
  `apt-get install --no-install-recommends && rm -rf /var/lib/apt/lists/*`).
- Copy lockfiles **before** source so the dependency layer caches well
  (`package-lock.json`/`pnpm-lock.yaml`, `composer.lock`, `poetry.lock`/
  `requirements.txt`, `go.sum`, `Gemfile.lock`).

Reference patterns (the agent adapts these to whatever stack the user picked):

- **Node/TS service:** 3 stages — `deps` (install with frozen lockfile),
  `builder` (compile), `runner` (copy `dist/` + prod node_modules, non-root, tini,
  healthcheck).
- **Python service:** single stage on `python:3.x-slim`, install deps, copy app,
  non-root, healthcheck. Use a virtualenv or `--user` install if you want a
  cleaner separation.
- **PHP / Laravel:** `php:8.x-fpm-alpine` runtime + `nginx` sidecar, OR a single
  image with `php-fpm` + nginx via supervisord. Run `composer install --no-dev
  --optimize-autoloader` in a build stage; copy `vendor/` + app into runtime.
  Run `php artisan migrate --force` and `php artisan config:cache` at boot.
- **Go service:** 2 stages — build static binary in `golang:1.x-alpine`, copy
  into `gcr.io/distroless/static` or `scratch`, healthcheck via a tiny `wget`
  sidecar or Go-native check.
- **Frontend with build step:** 3 stages — install, build, runtime serving the
  static assets (via the framework's standalone server, or via a tiny `nginx:alpine`
  image serving `dist/`).

### 7.4 `.dockerignore` (root)

Aggressive. The build context is the whole repo, so exclude:

- Dep folders: `node_modules`, `vendor`, `__pycache__`, `.venv`, `target`
- Build outputs: `dist`, `build`, `.next`, `.nuxt`, `.svelte-kit`, `.turbo`, `.nx`, `coverage`
- VCS / CI: `.git`, `.github`
- Env files: `.env`, `.env.*` (allow `!.env.example`)
- IDE / OS: `.vscode`, `.idea`, `.DS_Store`, `Thumbs.db`
- Logs: `*.log`
- Tests (if you don't ship them): `**/*.test.*`, `**/__tests__`, `**/tests`
- Docs: `*.md`, `**/*.md` (whitelist any READMEs you actually need at runtime)
- Local compose files: `docker-compose.yml`, `docker-compose.override.yml`

---

## 8. Environment configuration

- One **`.env.example`** at the repo root, fully commented, with sensible local
  defaults. **Checked in.**
- `.env` (local dev) and `.env.production` (server) are **never** committed and
  are listed in `.gitignore` and `.dockerignore`.
- Frontend env vars exposed to the browser are **build-time** in most frameworks.
  Document this loudly — changing them requires a rebuild + redeploy.
- Server-side secrets (DB password, JWT/app secret, third-party API keys) live
  in `.env.production` on the server, mounted via `env_file:` in the prod compose.
- CI/CD secrets live in GitHub Actions secrets:
  `SSH_PRIVATE_KEY`, `SSH_HOST`, `SSH_USER`, `SSH_KNOWN_HOSTS`, `GHCR_PULL_TOKEN`,
  any frontend build-time URLs.

---

## 9. CI — `.github/workflows/ci.yml`

Runs on every push to `main`/`develop` and on PRs. The exact steps depend on
the stacks, but the **shape** is fixed:

1. **install** — checkout, set up the toolchain(s) (Node, Python, PHP, Go, …),
   install deps with a **frozen lockfile**.
2. **lint + typecheck** — run linters and type checkers per service.
3. **unit tests** — per service.
4. **integration tests** — spin up service containers (DB, cache) via GHA
   `services:`, run migrations + seed, then run the integration suite. If an
   extra service (worker/optimizer/etc.) is needed, start it in the background
   and poll its health endpoint before running tests.
5. **build** — produce build artifacts per service to verify the build is green.

Use parallelism / "affected" detection where the toolchain supports it (e.g.
Nx, Turborepo, `dorny/paths-filter`) so CI doesn't get slow as the repo grows.

---

## 10. CD — `.github/workflows/deploy.yml`

Triggered on push to `main` (and `workflow_dispatch`). Two jobs:

### 10.1 `build` — build + push images to a registry

For each service:

- Tag images `<registry>/<owner>/<project>-<svc>:<sha_short>` and `:latest`.
- Use `docker/build-push-action@v6` with cache (`cache-from` / `cache-to:
  type=gha,scope=<svc>`).
- Pass build args (e.g. frontend's `*_API_URL`) from secrets.

Default registry is **GHCR** (`ghcr.io`); swap for ECR/GCR/Docker Hub if the
user prefers.

### 10.2 `deploy` — SSH deploy to the server

1. Set up SSH using `secrets.SSH_PRIVATE_KEY` and `secrets.SSH_KNOWN_HOSTS`
   (strict host key checking ON).
2. `scp` deploy artifacts to `/opt/<project>/staging/`:
   - `docker-compose.prod.yml`
   - `deploy/scripts/deploy.sh`
   - `deploy/nginx/*.conf`
3. `ssh` and run `bash /opt/<project>/staging/deploy.sh` with env vars
   `REGISTRY_OWNER`, `SHA`, `REGISTRY_TOKEN`, `REGISTRY_USER`.
4. **Smoke test** from the runner: `curl -fsS https://api.<domain>/health` and a
   2xx/3xx check on the frontend root. Fail the workflow if either fails.

Concurrency group `deploy-production` with `cancel-in-progress: false` so two
deploys never race.

---

## 11. The deploy script — `deploy/scripts/deploy.sh`

Runs **on the server**, idempotent, fail-fast (`set -euo pipefail`). Steps:

1. Verify required env vars (`REGISTRY_OWNER`, `SHA`, `REGISTRY_TOKEN`,
   `REGISTRY_USER`).
2. Verify the external `server_app_network` exists; abort with a helpful message
   if not (the reverse-proxy stack owns it).
3. Log in to the container registry.
4. `docker pull` each image at `:${SHA}`.
5. Copy reverse-proxy site `.conf` files from `/opt/<project>/staging/` into the
   proxy's `sites-available/` (or whatever directory it watches).
6. Validate proxy config (`docker exec nginx nginx -t` or equivalent); abort on
   failure.
7. Reload the proxy (`docker exec nginx nginx -s reload`).
8. Copy `docker-compose.prod.yml` to `/opt/<project>/`.
9. `docker compose -p <project> -f docker-compose.prod.yml --env-file
   .env.production up -d` with `<SVC>_IMAGE` env vars set to the SHA-tagged
   images.
10. Poll `docker inspect -f '{{.State.Health.Status}}'` for each service for up
    to ~2.5 min; on timeout, dump `docker compose logs --tail 50` and exit 1.
11. Prune old images (filter by `org.opencontainers.image.source` so you only
    prune this project's).

Always print bracketed status lines (`[deploy] …`) so the GHA log is readable.

The **whole script is generic** — it doesn't know whether the container inside
runs Node, Python, PHP, or Go. It only deals with images, networks, compose,
and healthchecks.

---

## 12. Reverse proxy

The reverse proxy (default: **nginx**, can be Traefik/Caddy if the user prefers)
is **a separate stack** — typically already running on the server, shared across
multiple apps. This project only **ships site configuration files** that the
deploy script drops into the proxy.

For nginx, two site files (one per public host):

- `<app>.<domain>-https.conf` — frontend
- `api.<app>.<domain>-https.conf` — API (+ optional `/<svc>/` rewrite for extra
  services)

Each file contains:

- HTTP→HTTPS redirect server block on `:80` with `/.well-known/acme-challenge/`
  served from `/var/www/certbot`.
- HTTPS server block on `:443 ssl http2` with Let's Encrypt cert paths, modern
  TLS config, HSTS, `X-Frame-Options`, `X-Content-Type-Options`.
- `upstream` blocks pointing at container names (`<project>_api:3001`, etc.)
  with `least_conn`, `keepalive`, `max_fails`, `fail_timeout`.
- `client_max_body_size` sized for the largest legitimate upload.
- Per-route rate limits via `limit_req` (login routes get tight limits).
- **Do not set CORS headers in the proxy** — the API does it. Duplicating breaks
  browsers with "Failed to fetch".

If the user picks Traefik or Caddy, the same logic applies via labels or
`Caddyfile`; the **rules** (HTTPS, HSTS, no-CORS-here, rate limits, body size)
don't change.

---

## 13. Server layout (one-time setup)

```
/opt/<project>/
├── docker-compose.prod.yml      # current
├── .env.production              # secrets, never committed
├── staging/                     # deploy script drops new artifacts here
└── backups/                     # database dumps

/root/server/<reverse-proxy>/
├── sites-available/             # *.conf files (one per host)
└── ...                          # owned by the proxy stack
```

External resources (managed by the proxy stack, not by this project):
TLS cert volumes, the shared `server_app_network`.

---

## 14. Operational runbook (put in `deploy/README.md`)

Always document:

- **Architecture summary** — services, hosts, ports, container names, language/
  framework chosen for each.
- **Networks** — internal vs shared.
- **Deployment trigger** — what causes a deploy.
- **Manual ops** — tail logs, exec a shell, run migrations, rollback to a
  specific SHA, take a DB backup.
- **TLS** — which cert covers which hosts, where renewal is configured.
- **Pointers** — links to the Dockerfiles, compose, workflow, proxy confs,
  deploy script.

---

## 15. Conventions the agent must enforce (regardless of stack)

- **Single source of truth for shared types/contracts:** `packages/contracts`.
  No copy-paste between frontend and backend.
- **Healthchecks everywhere.** Every long-running container has `HEALTHCHECK`
  in the Dockerfile and `healthcheck:` in compose. `depends_on` uses
  `condition: service_healthy`.
- **Non-root user** in production images. Use `tini` (or equivalent) as PID 1
  where the language needs it.
- **Multi-stage builds** for any compiled/built artifact; runtime image carries
  only what it needs.
- **Pin major versions** of base images and the toolchain (`.nvmrc`,
  `.python-version`, `go.mod` toolchain, `composer.json` `require.php`, etc.).
- **Frozen lockfiles in CI and Docker** (`pnpm install --frozen-lockfile`,
  `npm ci`, `composer install --no-dev`, `pip install -r requirements.txt`,
  `go mod download`, etc.). Lockfile is committed.
- **Don't publish DB/cache ports** to the host in production.
- **Migrations run on container start** in prod; never run dev-style commands
  against production.
- **CORS in the app, not in the proxy.**
- **Build-time vs runtime env vars** are clearly distinguished and documented.
- **Registry images tagged with both `:<sha_short>` and `:latest`** — deploys
  pin SHA, rollbacks repin to a previous SHA.
- **Smoke tests after every deploy** from the GHA runner; fail loudly.
- **`docs/` for design**, **`deploy/README.md` for ops**, **root `README.md` for
  getting started**.

---

## 16. Questions the agent must ask before scaffolding

If unspecified, ask the user (briefly):

1. **Frontend stack?** (Next.js, Nuxt, SvelteKit, Vite SPA, plain HTML, none, …)
2. **Backend stack?** (NestJS, Express/Fastify, Laravel, Django, FastAPI, Go, Rails, …)
3. **Database?** (Postgres default, or MySQL, Mongo, …)
4. **Cache / queue?** (Redis default, or none / RabbitMQ)
5. **Extra services?** (workers, ML, optimizer, scheduler)
6. **Auth model?** (JWT default, sessions+cookies, OAuth/OIDC, none)
7. **Project name and primary domain** (e.g. `myapp.example.com`).
8. **Deployment target?** (default: self-hosted server with shared nginx + GHCR
   + SSH; alternative: Vercel/Fly/Railway/Kubernetes — only if the user asks)
9. **Contract format for shared types?** (TS package if both ends are TS;
   OpenAPI otherwise; protobuf if RPC-heavy)

Everything else: pick the defaults in this document.

---

## 17. Bootstrap checklist for a new project

1. Create the root tree exactly as in §1 (empty placeholders are fine).
2. Initialize the toolchain manifests for the chosen stacks (workspace file +
   root `package.json` if Node-based; `composer.json` if PHP; `pyproject.toml`
   if Python; etc.). Root scripts (`dev`, `build`, `test`, `lint`) fan out to
   the per-app commands.
3. Scaffold `apps/frontend` and `apps/api` (and any extra services) in the
   chosen stacks, each with its own Dockerfile + healthcheck endpoint.
4. Create `packages/contracts` in the chosen contract format (§6) and wire it
   into both apps.
5. Write `.env.example`, `.dockerignore`, `.gitignore`, toolchain version pins.
6. Write **both** compose files (`docker-compose.yml`, `docker-compose.prod.yml`)
   following §7.
7. Write `.github/workflows/ci.yml` and `deploy.yml` per §9 and §10.
8. Write `deploy/scripts/deploy.sh` per §11 and the reverse-proxy site files per §12.
9. Write `deploy/README.md` (ops runbook) and root `README.md` (getting started).
10. First green CI before first deploy. First deploy is **manual** via
    `workflow_dispatch` after the server has `/opt/<project>/.env.production`,
    the proxy site files referenced (even as stubs), `server_app_network` created,
    and TLS certs issued.

If any of these steps is skipped, the project is not "DevOps ready" by this
blueprint's definition.
