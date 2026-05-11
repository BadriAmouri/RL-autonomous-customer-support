# P26 — RAG + Conversation Memory: Implementation Phases

> **Reference documents:**
> - `ARCHITECTURE_BLUEPRINT.md` — repo shape, Docker, CI/CD contracts (golden rule: blueprint wins over idiomatic layout)
> - `P26_RAG_Strategy.pdf` — full strategy: models, pipeline, schema, retrieval design
>
> **Stack:** Python · FastAPI · PostgreSQL · Redis · Qdrant · LlamaIndex · Docker
> **Current target:** Phase 1 — console simulation, fully functional, no web server

---

## Phase 0 — Project Scaffold
> Goal: repo exists, Docker stack boots, all services healthy, config locked

- [ ] Create monorepo root structure exactly as in blueprint §1
  ```
  p26-chatbot/
  ├── apps/
  │   ├── api/          ← Python FastAPI (orchestrator)
  │   └── rag/          ← Python FastAPI (RAG service)
  ├── packages/
  │   └── contracts/    ← shared Pydantic schemas
  ├── deploy/
  ├── docs/
  ├── .github/workflows/
  ├── docker-compose.yml
  ├── docker-compose.prod.yml
  ├── .env.example
  ├── .dockerignore
  └── .gitignore
  ```
- [ ] Write `docker-compose.yml` (local dev) with these services:
  - `postgres:16-alpine` — port 5433:5432, healthcheck `pg_isready`
  - `redis:7-alpine` — healthcheck `redis-cli ping`
  - `qdrant/qdrant:latest` — port 6333, healthcheck `/readyz`
  - `rag` — build from `apps/rag/Dockerfile`, port 8001, depends_on all three
  - *(api service added in Phase 2)*
- [ ] Write `.env.example` with every variable documented:
  ```
  # LLM
  LLM_ADAPTER=openai           # openai | ollama
  LLM_API_KEY=sk-...
  LLM_API_BASE=https://api.openai.com/v1
  LLM_MODEL=gpt-4o-mini

  # Postgres
  POSTGRES_HOST=localhost
  POSTGRES_PORT=5433
  POSTGRES_USER=p26
  POSTGRES_PASSWORD=p26dev
  POSTGRES_DB=p26

  # Redis
  REDIS_HOST=localhost
  REDIS_PORT=6379
  REDIS_TTL_HISTORY=7200       # 2h in seconds
  REDIS_TTL_SUMMARY=86400      # 24h in seconds

  # Qdrant
  QDRANT_HOST=localhost
  QDRANT_PORT=6333
  QDRANT_COLLECTION=telecom_kb

  # RAG
  EMBEDDING_MODEL=Alibaba-NLP/gte-multilingual-base
  RERANKER_MODEL=BAAI/bge-reranker-v2-m3
  RERANKER_ENABLED=true
  TOP_K_DENSE=15
  TOP_K_BM25=15
  TOP_K_RERANK=3
  CHUNK_SIZE=400
  CHUNK_OVERLAP=80
  MEMORY_WINDOW_K=10
  ```
- [ ] Pin Python version: create `.python-version` → `3.11`
- [ ] Create `apps/rag/requirements.txt` with pinned versions:
  ```
  fastapi==0.111.0
  uvicorn==0.29.0
  llama-index==0.10.43
  llama-index-vector-stores-qdrant==0.2.8
  llama-index-embeddings-huggingface==0.2.1
  llama-index-postprocessor-flag-embedding-reranker==0.1.2
  qdrant-client==1.9.1
  sentence-transformers==3.0.1
  FlagEmbedding==1.2.9
  psycopg2-binary==2.9.9
  redis==5.0.4
  sqlalchemy==2.0.30
  alembic==1.13.1
  openai==1.30.1
  python-dotenv==1.0.1
  rank-bm25==0.2.2
  ```
- [ ] Verify: `docker compose up` → all services pass healthchecks

**Checkpoint:** `docker compose ps` shows all services as `healthy`. `docker compose down` and `up` again — still healthy.

---

## Phase 1 — Console Simulation
> Goal: type a query in the terminal, get a grounded answer, give feedback, see it logged in Postgres

### 1.1 — Database Schema
- [ ] Create `apps/rag/src/db/` module
- [ ] Write SQLAlchemy models for all three tables:
  - `sessions` (id UUID, created_at, updated_at, language, category, summary)
  - `messages` (id UUID, session_id FK, role, content, timestamp, layer_path, chunks_used JSONB)
  - `feedback` (id UUID, message_id FK, session_id FK, helpful BOOL, ujcs_score FLOAT, reward FLOAT, timestamp)
- [ ] Create `alembic.ini` and `apps/rag/migrations/`
- [ ] Write initial migration: `alembic revision --autogenerate -m "initial_schema"`
- [ ] Apply: `alembic upgrade head`
- [ ] Verify: `psql` → `\dt` shows all three tables with correct columns and indexes

**Checkpoint:** Insert a test session row, query it back, delete it. No errors.

### 1.2 — Config Layer
- [ ] Create `apps/rag/config.py` — single `Settings` class using `pydantic-settings`
- [ ] Every env var from `.env.example` maps to a typed field with a default
- [ ] No other file imports env vars directly — all go through `config.py`
- [ ] Verify: import `Settings` in a Python shell, print all fields — correct values from `.env`

### 1.3 — Model Adapter
- [ ] Create `apps/rag/src/llm_adapter.py`
- [ ] `BaseLLMAdapter` abstract class with `complete(system: str, messages: list[dict]) -> str`
- [ ] `OpenAIAdapter(BaseLLMAdapter)` — calls any OpenAI-compatible endpoint using `LLM_API_BASE` + `LLM_API_KEY`
- [ ] `OllamaAdapter(BaseLLMAdapter)` — calls `localhost:11434` (stub is enough for Phase 1)
- [ ] Factory function `get_adapter() -> BaseLLMAdapter` reads `LLM_ADAPTER` from config
- [ ] Verify: call `OpenAIAdapter().complete("You are helpful.", [{"role":"user","content":"say hi"}])` → response string

**Checkpoint:** Swap `LLM_ADAPTER=ollama` in `.env` → `get_adapter()` returns `OllamaAdapter`. Swap back. No code changes required.

### 1.4 — Embedding Model
- [ ] Create `apps/rag/src/embedder.py`
- [ ] Load `gte-multilingual-base` via `HuggingFaceEmbedding` from LlamaIndex
- [ ] Model loaded **once at module import** (not per request)
- [ ] `embed_query(text: str) -> list[float]` — single query embedding
- [ ] `embed_batch(texts: list[str]) -> list[list[float]]` — batch for ingestion
- [ ] Verify: embed `"LOS light blinking red"` → list of 768 floats. Embed same text twice → identical vectors.

### 1.5 — Qdrant Setup
- [ ] Create `apps/rag/src/vector_store.py`
- [ ] Connect to Qdrant using `QDRANT_HOST` and `QDRANT_PORT` from config
- [ ] `ensure_collection()` — creates `telecom_kb` collection if not exists:
  - `vectors_config`: size=768, distance=Cosine
  - `sparse_vectors_config`: for BM25/sparse retrieval
- [ ] Verify: call `ensure_collection()` twice — idempotent, no error on second call

### 1.6 — Knowledge Base Ingestion
- [ ] Create `apps/rag/data/kb/` directory with at least 2 markdown files per category (start with 3 categories minimum)
- [ ] File format:
  ```markdown
  ## <Title>
  **Category:** fiber_modem
  **Languages:** en, fr, ar
  <body text>
  ### <Subsection>
  <content>
  ```
- [ ] Create `apps/rag/src/ingestor.py`:
  - `load_documents(kb_dir: Path) -> list[Document]` — walk `kb/` recursively, read `.md` files
  - `chunk_documents(docs) -> list[TextNode]` — `MarkdownNodeParser` first, fallback to `SentenceSplitter(400, 80)`
  - `attach_metadata(nodes) -> list[TextNode]` — extract category/language from file frontmatter, attach as payload
  - `upsert_to_qdrant(nodes)` — embed each node, upsert to Qdrant with payload
  - `run_ingestion(kb_dir)` — orchestrate full pipeline, log counts per category
- [ ] Create `apps/rag/ingest.py` — CLI entry point: `python ingest.py --kb-dir data/kb`
- [ ] Verify: run ingestion → `qdrant_client.count("telecom_kb")` returns > 0

**Checkpoint:** Ingest, check count, delete collection, ingest again — same count. Idempotent.

### 1.7 — Retrieval Pipeline
- [ ] Create `apps/rag/src/retriever.py`
- [ ] `HybridRetriever` class:
  - `__init__`: loads Qdrant index via LlamaIndex `QdrantVectorStore`, initialises `VectorIndexRetriever` (top_k=15) and `BM25Retriever` (top_k=15)
  - `retrieve(query: str, category: str, language: str) -> list[NodeWithScore]`:
    1. Add Qdrant metadata filter: `must: category == category`
    2. Run dense retrieval → 15 candidates
    3. Run BM25 retrieval (wrapped in try/except, fallback to dense-only on error)
    4. Fuse via `QueryFusionRetriever` with RRF
    5. If `RERANKER_ENABLED`: pass top-20 to `FlagEmbeddingReranker` → return top-3
    6. Return top-3 `NodeWithScore` objects
- [ ] Verify: call `retrieve("LOS blinking red", "fiber_modem", "en")` → 3 nodes, each with text and metadata

**Checkpoint:** Disable reranker via env var → retriever still returns 3 results (from fusion). Re-enable → scores change.

### 1.8 — Session Store (Redis + Postgres)
- [ ] Create `apps/rag/src/session_store.py`
- [ ] `SessionStore` class with injected db session and redis client:
  - `get_session(session_id: str) -> Session` — fetch from Postgres, create if not exists
  - `get_history(session_id: str) -> list[dict]` — check Redis first; on miss, load last K messages from Postgres, write to Redis, return
  - `get_summary(session_id: str) -> str | None` — check Redis; on miss, load from `sessions.summary` in Postgres
  - `append_message(session_id, role, content, layer_path, chunks_used) -> Message` — **write to Postgres first**, then update Redis cache
  - `update_summary(session_id, summary: str)` — write to `sessions.summary` in Postgres, update Redis summary key
  - `log_feedback(message_id, session_id, helpful, ujcs, reward) -> Feedback` — insert into `feedback` table in Postgres, append to `reward_log.jsonl`
- [ ] Verify:
  - Create session, append 2 messages → check Postgres `messages` table has 2 rows
  - Flush Redis (`redis-cli FLUSHDB`) → call `get_history()` → data comes back from Postgres, Redis re-warmed
  - Call `log_feedback()` → row in `feedback` table + line in JSONL

**Checkpoint (critical):** Stop Redis container. Call `get_history()`. Data must still return from Postgres. No crash.

### 1.9 — Summarisation
- [ ] Add `summarise_if_needed(session_id: str, session_store: SessionStore)` to `session_store.py`
- [ ] Logic:
  1. Load history from session store
  2. If `len(history) <= K`: return (no-op)
  3. Extract oldest 5 turns
  4. Call `llm_adapter.complete(SUMMARISE_SYSTEM_PROMPT, oldest_5_turns)`
  5. Write summary to Postgres (`session_store.update_summary()`)
  6. Evict oldest 5 turns from Redis history key (leave in Postgres)
- [ ] `SUMMARISE_SYSTEM_PROMPT = "Summarise the following customer support conversation in 2 sentences, preserving the key issue and resolution status."`
- [ ] Verify: create a session with 12 turns → `summarise_if_needed()` → summary written to Postgres, Redis history has 7 turns (12 - 5), Postgres still has all 12

### 1.10 — Pipeline Orchestrator
- [ ] Create `apps/rag/src/pipeline.py`
- [ ] `PipelineResult` dataclass: `response, session_id, layer_path, chunks_used, ujcs_score`
- [ ] `Pipeline` class:
  - `run(user_message: str, session_id: str, category: str = "general") -> PipelineResult`
  - Step 1: fetch history + summary from session store
  - Step 2: detect language (simple regex: Arabic unicode range → "ar", French accents → "fr", else "en")
  - Step 3: retrieve chunks via `HybridRetriever`
  - Step 4: build prompt with system instructions + chunks + conversation history + user message
  - Step 5: call LLM adapter → response string
  - Step 6: append both messages (user + assistant) to session store
  - Step 7: run `summarise_if_needed()`
  - Step 8: compute UJCS score (stub for now: `0.6 * 1.0 + 0.4 * 1.0 = 1.0`)
  - Return `PipelineResult`

### 1.11 — Console Loop
- [ ] Create `apps/rag/main.py` — entry point for Phase 1:
  ```
  startup: load models, ensure Qdrant collection, run Alembic migrations
  print welcome banner
  generate session_id (uuid4)

  loop:
    input("You: ")
    if "quit" / "exit": break
    result = pipeline.run(user_message, session_id)
    print(f"Bot: {result.response}")
    print(f"[{result.layer_path} | UJCS: {result.ujcs_score:.2f} | chunks: {len(result.chunks_used)}]")
    helpful = input("Helpful? [y/n]: ").strip().lower()
    reward = 0.9 if helpful == "y" else -0.1
    session_store.log_feedback(last_message_id, session_id, helpful=="y", result.ujcs_score, reward)

  on exit: print session summary, total turns, final reward average
  ```
- [ ] Verify full end-to-end:
  1. Run `python main.py`
  2. Ask "My LOS light is blinking red" → get a grounded answer with fiber modem content
  3. Answer y → row in `feedback` table, line in JSONL
  4. Ask 2 follow-up questions about the same issue → history maintained
  5. Kill process → restart with same session_id → history loads from Postgres

**Checkpoint (Phase 1 complete):** All of the above working. `psql` shows populated sessions, messages, and feedback tables. JSONL file has matching rows.

---

## Phase 2 — FastAPI Wrapper
> Goal: same pipeline, now behind HTTP endpoints. Zero changes to pipeline code.

- [ ] Create `apps/api/` service with its own `Dockerfile`
- [ ] Expose `GET /health` → 200 when Postgres + Redis + Qdrant reachable
- [ ] `POST /chat` → `{session_id, message, category}` → calls `pipeline.run()` → `{response, layer_path, ujcs_score, chunks_used}`
- [ ] `POST /feedback` → `{message_id, session_id, helpful}` → calls `session_store.log_feedback()`
- [ ] `GET /session/{id}` → returns full session history from Postgres
- [ ] `POST /ingest` → triggers ingestion pipeline (async job)
- [ ] Add `api` service to `docker-compose.yml` with healthcheck on `/health`
- [ ] CORS configured in the app (not in proxy) per blueprint §4
- [ ] Structured JSON logs to stdout per blueprint §4

---

## Phase 3 — Local Model
> Goal: replace API key with fine-tuned Qwen3-8B via Ollama. Zero pipeline changes.

- [ ] Implement `OllamaAdapter.complete()` — calls `http://localhost:11434/api/chat`
- [ ] Add `ollama` service to `docker-compose.yml`
- [ ] Test: `LLM_ADAPTER=ollama LLM_MODEL=qwen3:8b` in `.env` → pipeline runs identically
- [ ] Document in `deploy/README.md`: how to pull the fine-tuned model into Ollama

---

## Phase 4 — Frontend
> Goal: React chat UI replaces console loop

- [ ] Create `apps/frontend/` with React + TypeScript
- [ ] Chat component: message list, input box, send button
- [ ] Thumbs up/down buttons after each bot response → calls `POST /feedback`
- [ ] Session persisted in localStorage (session_id)
- [ ] Language toggle: EN / FR / AR → sent as `category` hint to API
- [ ] Add `frontend` service to `docker-compose.yml`

---

## Phase 5 — Reward Model Retraining
> Goal: Postgres feedback table feeds XLM-RoBERTa RM retraining

- [ ] Export script: `SELECT * FROM feedback JOIN messages` → preference pairs JSONL
- [ ] Retraining pipeline (separate notebook / script) — XLM-RoBERTa fine-tune on chosen/rejected pairs
- [ ] Updated RM replaces proxy scoring in pipeline
- [ ] Continuous loop: new feedback → scheduled export → retrain → redeploy

---

## Invariants — Must Hold at Every Phase

| Rule | Check |
|------|-------|
| Postgres is source of truth | Kill Redis → history still loads |
| Redis is cache only | Redis miss → Postgres fallback → Redis re-warmed |
| Model adapter is swappable | Change `LLM_ADAPTER` env var → different backend, no code change |
| Retrieval is category-scoped | Query with wrong category → different chunks returned |
| BM25 failure is non-fatal | Force BM25 error → dense-only fallback, no crash |
| Ingestion is idempotent | Run ingestion twice → same Qdrant count |
| Summarisation writes Postgres first | Check `sessions.summary` before checking Redis |
| All config from env vars | No hardcoded URLs, keys, or credentials anywhere |

---

## File Structure — Phase 1 Complete

```
p26-chatbot/
├── apps/
│   └── rag/
│       ├── Dockerfile
│       ├── requirements.txt
│       ├── alembic.ini
│       ├── main.py                    ← console loop
│       ├── ingest.py                  ← CLI ingestion entry point
│       ├── config.py                  ← all env vars, single source
│       ├── migrations/
│       │   └── versions/
│       │       └── 001_initial_schema.py
│       ├── src/
│       │   ├── db/
│       │   │   ├── models.py          ← SQLAlchemy: Session, Message, Feedback
│       │   │   └── connection.py      ← engine, SessionLocal factory
│       │   ├── llm_adapter.py         ← BaseLLMAdapter, OpenAIAdapter, OllamaAdapter
│       │   ├── embedder.py            ← gte-multilingual-base, loaded once
│       │   ├── vector_store.py        ← Qdrant connection, ensure_collection()
│       │   ├── ingestor.py            ← chunk → embed → upsert pipeline
│       │   ├── retriever.py           ← HybridRetriever: dense + BM25 + reranker
│       │   ├── session_store.py       ← Redis cache + Postgres write
│       │   └── pipeline.py            ← Pipeline.run() orchestrator
│       └── data/
│           ├── kb/
│           │   ├── fiber_modem/
│           │   ├── wifi_connectivity/
│           │   ├── internet_speed/
│           │   └── ...
│           └── reward_log.jsonl       ← Phase 1 console mirror of feedback table
├── docker-compose.yml
├── docker-compose.prod.yml
├── .env.example
├── .gitignore
├── .dockerignore
└── docs/
    ├── P26_RAG_Strategy.pdf
    └── ARCHITECTURE_BLUEPRINT.md
```