# P26 — RL Customer Support: Local Run Guide

End-to-end steps to bring up Postgres + Redis + Qdrant and run the Phase 1
RAG console (`apps/rag/main.py`) on macOS.

All commands assume you are at the repo root:
`RL-autonomous-customer-support/`.

---

## 0. Prerequisites (one-time, machine-level)

- Python 3.11 (the project requires 3.11; macOS default `python3` is too old)
- Docker runtime — Docker Desktop or Colima
- `huggingface-cli` (installed via the `transformers` pip package; needed for
  pre-pulling models on a slow link)

If you are starting from a fresh clone, run the one-time setup in section 1
once. On every later session, skip to section 2.

---

## 1. One-time setup (first clone, or after dependency changes)

### 1.1 Create the Python virtualenv

```bash
cd apps/rag
python3.11 -m venv .venv
source .venv/bin/activate
pip install --default-timeout=600 --retries 10 -r requirements.txt
pip install pytest hf_transfer
```

`hf_transfer` is optional but recommended — it parallelises HuggingFace
downloads and is much more resilient on a flaky connection.

### 1.2 Configure `.env`

Copy the template and fill in a real LLM key:

```bash
cd ../..                          # back to repo root
cp .env.example .env
```

Edit `.env` and set at minimum:

```env
LLM_ADAPTER=openai
LLM_API_BASE=https://api.groq.com/openai/v1
LLM_MODEL=llama-3.1-8b-instant
LLM_API_KEY=gsk_...               # your real Groq key
```

(Or substitute OpenAI / OpenRouter values — any OpenAI-compatible endpoint.)

### 1.3 Start the Docker stack and run migrations

```bash
docker compose up -d              # postgres, redis, qdrant
cd apps/rag
source .venv/bin/activate
alembic upgrade head              # creates sessions, messages, feedback tables
```

### 1.4 Pre-pull the ML models (slow link only)

The embedder (~600 MB) and reranker (~2.2 GB) are downloaded on first use.
On a fast link you can skip this; on a slow one, kick them off explicitly
so they don't time out mid-pipeline:

```bash
HF_HUB_ENABLE_HF_TRANSFER=1 huggingface-cli download Alibaba-NLP/gte-multilingual-base
HF_HUB_ENABLE_HF_TRANSFER=1 huggingface-cli download BAAI/bge-reranker-v2-m3
```

### 1.5 Ingest the knowledge base

```bash
python ingest.py                  # idempotent; safe to re-run any time
```

A healthy run prints `collection total > 0` and is unchanged on a second run.

---

## 2. Daily run (every time you re-open the repo)

Open **two terminals** at the repo root.

### Terminal 1 — Docker stack (Postgres + Redis + Qdrant)

```bash
docker compose up -d              # boots the three infra containers
docker compose ps                 # should show all three as "healthy"
```

> If Docker isn't running yet: open Docker Desktop, or `colima start`.

> If Postgres data was wiped (e.g. you deleted the volume), re-run
> `cd apps/rag && source .venv/bin/activate && alembic upgrade head`.

### Terminal 2 — The RAG console (Phase 1 entrypoint)

```bash
cd apps/rag
source .venv/bin/activate
python main.py
```

You'll get a prompt:

```
P26 — Telecom Support (Phase 1 console)
  adapter=openai  model=llama-3.1-8b-instant
  collection=telecom_kb  reranker=on
  type :help for commands, :quit or Ctrl-D to exit
you>
```

Type a question. Slash commands: `:help`, `:new`, `:session`, `:history`,
`:quit`. First turn takes ~30 s (loading the embedder + reranker into
memory); subsequent turns are sub-3 s.

> If you've changed any KB markdown file, re-run `python ingest.py` first.

---

## 3. Smoke tests

From `apps/rag/` with the venv active:

```bash
# Fast unit tests — no services, no model loading. ~1 second.
make test

# Integration without ML — DB / Redis / Qdrant CRUD. ~2 seconds.
pytest -m "integration and not slow"

# Heavy — loads the embedder + reranker, hits Groq. ~3 minutes.
make test-slow

# Golden 10-query eval set (writes eval/last_run.json).
make eval
```

A healthy `make eval` ends with `10/10 queries passed all checks`.

---

## 4. Ports cheat sheet

| Service     | URL / Port                                |
|-------------|-------------------------------------------|
| Postgres    | `localhost:5434` → container `5432`        |
| Redis       | `localhost:6379`                          |
| Qdrant      | `http://localhost:6333` (dashboard, REST) |
| Ollama (P3) | `http://localhost:11434` (when used)      |

Phase 1 has **no HTTP server of its own** — the RAG service is invoked via
`python main.py`. The FastAPI layer ships in Phase 2.

---

## 5. Shutdown

```bash
# Ctrl-D or :quit in the console, then:
docker compose down               # stop the three containers (data persisted)
# or, to wipe state and start fresh next time:
docker compose down -v            # also removes the named volumes
```

---

## 6. Viewing the data

### 6.1 psql against the running container

```bash
docker compose exec postgres psql -U p26 -d p26
# inside psql:  \dt                                 list tables
#               SELECT count(*) FROM sessions;
#               SELECT count(*) FROM messages;
#               SELECT count(*) FROM feedback;
#               SELECT role, left(content,80), timestamp FROM messages
#                 ORDER BY timestamp DESC LIMIT 20;
```

### 6.2 Redis CLI

```bash
docker compose exec redis redis-cli
# inside:       KEYS session:*
#               GET session:<UUID>:history
#               TTL session:<UUID>:history
```

### 6.3 Qdrant dashboard

Open `http://localhost:6333/dashboard` — browse the `telecom_kb`
collection, inspect points and payloads, run a quick search.

### 6.4 Reward log (Phase 1 mirror of the `feedback` table)

```bash
tail -f apps/rag/data/reward_log.jsonl
```

### 6.5 GUI clients (TablePlus / DBeaver / pgAdmin)

Connection settings:
- Host: `localhost`
- Port: `5434`
- Database: `p26`
- User: `p26`
- Password: `p26dev`

---

## 7. Troubleshooting

**`alembic`/`pip`/`pytest` runs against anaconda instead of the venv**
Your shell isn't in the venv. Prompt should show `(.venv)` first. If not:
```bash
cd apps/rag && source .venv/bin/activate
which pytest    # must end in apps/rag/.venv/bin/pytest
```

**Postgres won't start: `Bind for 0.0.0.0:5434 failed: port is already allocated`**
Another Postgres is on that port. Either stop it, or change `POSTGRES_PORT`
in `.env` (and the matching `:5434` in `docker-compose.yml`) to a free port,
then update `DATABASE_URL` to match.

**`ModuleNotFoundError: No module named 'pydantic_settings'` (etc.)**
The venv is active but the deps aren't installed there. Run
`pip install -r requirements.txt` (and `pip install pytest hf_transfer` for
the test extras).

**`AttributeError: 'QdrantClient' object has no attribute 'search'`**
`qdrant-client >= 1.15` removed `.search()`. The retriever uses
`.query_points()` instead — already fixed in `src/retriever.py`.

**HuggingFace download stalls partway**
The default downloader doesn't recover from a dropped connection. Kill it
and retry with `hf_transfer`:
```bash
HF_HUB_ENABLE_HF_TRANSFER=1 huggingface-cli download BAAI/bge-reranker-v2-m3
```
Downloads resume from the existing cache; nothing is re-downloaded.

**`LLMAdapterError: LLM_API_KEY is not set`**
Edit `.env` and put your real key on the `LLM_API_KEY=` line. The default
`sk-replace-me` is rejected on purpose.

**`LLMAdapterError: Ollama is not reachable`**
You flipped `LLM_ADAPTER=ollama` but Ollama isn't running. Either set it
back to `openai`, or run `ollama serve` and `ollama pull qwen3:8b` first.

**First turn is very slow (~30 s)**
Expected — the embedder loads (~13 s) and the reranker loads on MPS (~7 s)
on the first call. Subsequent turns are sub-3 s. To skip the reranker on a
weak machine: `RERANKER_ENABLED=false` in `.env`.

**Postgres/Redis/Qdrant not reachable**
`docker compose ps` should show all three as `(healthy)`. If not, check
Docker is running (`docker info`), then `docker compose up -d`.

**Tests hang on the reranker**
First slow-suite run downloads ~2.2 GB. If it stalls, kill it and pre-pull
the model with the `hf_transfer` command from §1.4. Then `make test-slow`.

**Redis is down — does the app crash?**
No (Rule 1). Every Redis call is wrapped — reads fall through to Postgres,
writes still hit Postgres. You'll see warning logs but no exception.
