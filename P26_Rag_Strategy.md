<!-- P26 RAG Strategy — converted from LaTeX source -->
<!-- Reference: P26_RAG_Strategy.pdf | ENSIA RL Module 2025/2026 -->

# P26 — RL Customer Support Chatbot
## RAG + Conversation Memory — Implementation Strategy Document

| | |
|---|---|
| **Project** | ENSIA P26 — RL Module 2025/2026 |
| **Domain** | Algeria Telecom — Broadband & Network Support |
| **Languages** | English / French / Modern Standard Arabic |
| **Phase** | Phase 1 — Console Simulation |
| **Date** | May 2026 |

> **Scope of this document.** This document defines the full strategy for implementing the RAG pipeline and conversation memory layer of the P26 chatbot. It covers architecture decisions, tool and model selection, pipeline design, and the expansion roadmap. It does *not* contain implementation code.

---


# Introduction

## What We Are Implementing

The P26 system is a multilingual telecom customer support chatbot trained using Reinforcement Learning from Human Feedback (RLHF). The full system consists of five runtime layers (L1 through L5) through which every user query passes.

This document focuses exclusively on two of those layers — the two that form the **core intelligence of the system**:

-   **L3 — RAG Reply:** Retrieval-Augmented Generation. Given a user query and a telecom knowledge base, retrieve the most relevant passages and use them to ground the LLM's response. This prevents hallucination and keeps answers factually anchored.

-   **L5 — Conversation Memory:** Persistent multi-turn memory. Maintain a session store so the agent remembers what was said earlier in the conversation, and summarise old turns when the context window fills up.

All other layers (L1 intent classification, L2 FAQ check, L4 reward collection) are treated as accessories in this phase and are *not* the subject of this document.

## What Will Be Tackled Now — Phase 1

Phase 1 is a **console simulation**: a fully functional Python pipeline that runs end-to-end in the terminal, with no web server, no frontend, and no Docker orchestration. The goals of this phase are:

1.  Validate the retrieval pipeline — does the system return relevant telecom passages for real multilingual queries?

2.  Validate conversation memory — does the agent maintain coherent context across multiple turns?

3.  Generate reward logs — does L4 feedback flow into `reward_log.jsonl` correctly?

4.  Identify failure modes before the system is wrapped in an API.

The LLM is accessed via an external API key (any OpenAI-compatible endpoint). The fine-tuned Qwen3-8B model replaces this in Phase 3 via a one-line config change in the model adapter.

## Assumptions


> **⚠️ Important**
>
> **Assumptions that constrain this design:**
>
> 1.  **Knowledge base size:** Up to 500 MB of telecom documentation. Content covers broadband internet, fiber modems, WiFi configuration, billing, network security, and device connectivity — based on analysis of the 2,091-entry training dataset.
>
> 2.  **Languages:** MSA Arabic (40%), English (30%), French (30%). All three languages must be handled by a single embedding model without language-specific switching.
>
> 3.  **Model serving:** An OpenAI-compatible API key is used for both generation and summarisation in Phase 1. No local GPU is required.
>
> 4.  **Memory persistence:** Conversation history must survive process restarts, container crashes, and Redis TTL expiry. **PostgreSQL is the source of truth** for all sessions, messages, and reward events — active from Phase 1. Redis is a speed cache only: if a Redis key expires, the API falls back to Postgres and re-warms the cache. No data is ever stored exclusively in Redis.
>
> 5.  **Session ownership:** The API layer (`apps/api`) owns all session state. The RAG service (`apps/rag`) is stateless — it receives conversation history as part of every request.
>
> 6.  **Retrieval, not generation:** RAG returns grounded context. The response quality optimisation (DPO training) is handled separately by the ML team and is outside the scope of this document.


# Architecture

## Overall System Architecture

Following the `ARCHITECTURE_BLUEPRINT.md`, the system is a monorepo with each capability isolated in its own service under `apps/`. RAG is a separate Python FastAPI service because it has different dependencies (sentence-transformers, LlamaIndex, Qdrant client), a different scaling profile, and manages its own vector store state.


**Figure: Service Architecture**

```
User (console)
    ↓
apps/api  (orchestrator)
    ├──→ apps/rag (POST /query)
    │         ├──→ Qdrant (vector search)
    │         └──→ LLM API (generation)
    ├──→ Redis (R/W cache — speed)
    └──→ PostgreSQL (write all turns — source of truth)
```
*The browser/console communicates only with `apps/api`. The RAG service is never called directly by the client.*


## The Five-Layer Runtime

Every user query passes through five layers. RAG and memory correspond to L3 and L5 respectively.

|  | Layer | Responsibility | Scope |
|---|---|---|---|
| L1 | Intent | Classify query into category | Accessory — Phase 2 |
| L2 | FAQ Check | Semantic lookup in FAQ DB | Accessory — Phase 2 |
| **L3** | **RAG Reply** | **Retrieve + generate grounded answer** | **This document** |
| L4 | Reward | Collect feedback, log reward | Accessory — Phase 2 |
| **L5** | **Memory** | **Persist session, summarise history** | **This document** |


## Session Ownership — Design A

The API (`apps/api`) owns all session state. On every request it:

1.  Fetches `{summary + last N turns}` from Redis by `session_id`

2.  Appends the new user message

3.  Sends `{history, query, category}` to `POST /query` on the RAG service

4.  Receives the response and updated history

5.  Writes the updated state back to Redis

The RAG service is **stateless**: it receives everything it needs per request and returns everything the API needs. This makes it safe to kill and restart without losing any session data.

# Tools and Models

## Selection Rationale

Every tool and model in the stack was chosen under two constraints: it must run free and locally where possible, and it must be swappable via a single environment variable without changing application code.

## Summary Table

| Component | Tool / Model | Free? | Role in the system |
|---|---|---|---|
| Embedding model | `gte-multilingual-base` | Yes | Converts queries and KB chunks into 768-d vectors. Handles EN/FR/AR natively. |
| Vector store | Qdrant (Docker) | Yes | Stores and searches embeddings. Supports hybrid dense+sparse search and payload filtering. |
| Sparse retriever | BM25 (via LlamaIndex) | Yes | Keyword-based retrieval. Complements dense search for Arabic morphological matches. |
| Reranker | `bge-reranker-v2-m3` | Yes | Cross-encoder that re-scores top-20 candidates and returns top-3. Multilingual. |
| RAG orchestration | LlamaIndex | Yes | Manages chunking, embedding, retrieval fusion, and reranking pipeline. |
| LLM (Phase 1) | API key (any OpenAI-compatible) | No | Generates final response from retrieved context. Summarises old turns in L5. |
| LLM (Phase 3) | Qwen3-8B (local, Ollama) | Yes | Replaces the API key. Same interface via the model adapter. |
| Session cache | Redis | Yes | Speed layer only. Stores last K turns and summary for fast access. TTL-managed. Falls back to Postgres on cache miss. |
| Persistent store | PostgreSQL | Yes | Source of truth for all sessions, messages, and reward events. Active from Phase 1. Never lost on restart. |
| Chunker | LlamaIndex `MarkdownNodeParser` + `SentenceSplitter` | Yes | Splits KB documents by heading (Markdown) or fixed window (plain text, 400 tokens, 80 overlap). |
| Framework | FastAPI + Uvicorn | Yes | HTTP server for `apps/rag`. Exposes `/health`, `/query`, `/ingest`. |


## Why These Specific Choices


> **ℹ️ Note**
>
> **gte-multilingual-base over paraphrase-multilingual-mpnet-base-v2:** The project's own architecture documents already referenced `paraphrase-multilingual-mpnet-base-v2`. The upgrade to `gte-multilingual-base` gives encoder-only architecture (10× faster inference), explicit Arabic and French support in the training data, native sparse vector generation (enabling hybrid search without a separate BM25 pass), and an MTEB multilingual score of 70.58 — ranking 1st as of June 2025.
>
> **bge-reranker-v2-m3 over ms-marco-MiniLM-L-12-v2:** The previous RAG project used `ms-marco-MiniLM-L-12-v2` and identified it as a weakness — the model is English-only, meaning French and Arabic queries received poor reranking precision. `bge-reranker-v2-m3` is a multilingual cross-encoder and is a drop-in replacement in the LlamaIndex reranking interface.
>
> **Qdrant over Weaviate:** The previous project used Weaviate and experienced silent batch ingest failures and difficult debugging. Qdrant is Rust-based (no GC pauses), has explicit payload filtering inside the HNSW index traversal, and is the default specified in the Architecture Blueprint.


# Knowledge Base Design

## Category Taxonomy

Based on analysis of the 2,091-entry training dataset, the telecom knowledge base uses the following category taxonomy. Each category maps to a Qdrant payload field and a subdirectory in the knowledge base.

| Category | Share | Example topics |
|---|---|---|
| `network_config` | 26.2% | Router settings, VPN, DNS, DHCP, WPA2/WPA3, MAC filtering |
| `wifi_connectivity` | 17.9% | 2.4GHz vs 5GHz, repeaters, mesh systems, signal range |
| `concepts_howto` | 11.3% | Restart vs reset, protocol explanations, OSI model |
| `internet_speed` | 9.8% | Upload/download asymmetry, buffering, bandwidth, ping |
| `fiber_modem` | 9.6% | LOS light, ONT reset, ADSL vs fiber, signal quality |
| `device_issues` | 5.5% | PC no internet, laptop vs phone on same WiFi, PS5 Ethernet |
| `data_quota` | 2.6% | Quota exhaustion, roaming charges, data balance check |
| `billing_account` | 0.8% | Incorrect charges, phishing SMS, account suspension |
| `security` | 1.3% | Phishing, firewall, DDoS, WPA3 upgrade rationale |


## Document Format and Scalability

Each knowledge base entry is a Markdown file stored under `apps/rag/data/kb/<category>/`. A document follows this structure:

    ## LOS Light Blinking Red on Fiber Modem

    **Category:** fiber_modem
    **Languages:** en, fr, ar

    The LOS (Loss of Signal) indicator blinks red when the optical
    path between the modem and the exchange is interrupted.

    ### Diagnostic Steps
    1. Check the fiber cable for physical bends or damage near the modem.
    2. Ensure the SC/APC connector is fully seated in the ONT port.
    3. Power-cycle the ONT: unplug for 30 seconds, replug.
    4. If LOS persists after 5 minutes, the fault is upstream — contact support.

This format allows the `MarkdownNodeParser` to split cleanly on `##` and `###` headings, preserving section context in every chunk. Metadata fields (`category`, `language`) are written into the Qdrant payload at ingest time and used as filters at query time.

Scalability is handled by incremental ingestion: adding a new document triggers only the ingestion of that document — not a full re-index of the collection.

# Ingestion Pipeline

The ingestion pipeline is an **offline process** that runs once at startup and again whenever the knowledge base changes. It does not run during query processing.


**Figure: Ingestion Pipeline** *(offline process)*

```
Raw Markdown / Plain Text
    ↓ Chunker (MarkdownNodeParser / SentenceSplitter 400tok, 80 overlap)
    ↓ Embedder (gte-multilingual-base → 768-d dense vector)
    ↓ Metadata Attachment (category, language, source, heading)
    ↓ Qdrant Upsert (point = vector + payload)
```


## Chunking Strategy

Two chunkers are used depending on document format:

-   **Markdown documents** (structured KB articles): `MarkdownNodeParser` from LlamaIndex. Splits on `##` and `###` headings. Each chunk inherits the heading as its title — the heading appears in the Qdrant payload and is included in the LLM context.

-   **Plain text** (extracted from PDFs or unstructured sources): `SentenceSplitter` with `chunk_size=400`, `chunk_overlap=80`. The overlap prevents context loss at chunk boundaries.

The 512-token fixed window from the previous project caused mid-section splits in longer technical documents. The heading-based approach eliminates this for structured content.

## Metadata Payload

Every Qdrant point carries the following payload alongside its vector:

| Field | Type | Purpose |
|---|---|---|
| `category` | string | Used as a Qdrant must-filter at query time |
| `language` | string | `en`, `fr`, or `ar` |
| `source_file` | string | Path to the original document for citation |
| `heading` | string | Section heading (from MarkdownNodeParser) |
| `chunk_index` | integer | Position within the source document |
| `ingested_at` | datetime | Enables incremental updates (skip if unchanged) |


# Retrieval Pipeline

## Overview

The retrieval pipeline is the **online** path — it executes on every user query. It uses a three-stage strategy: dense retrieval, BM25 sparse retrieval, and cross-encoder reranking.


**Figure: Retrieval Pipeline** *(runs on every query)*

```
User Query
    ↓ Embed (gte-multilingual-base)
    ├──→ Dense Retrieval  (top-15)  ─┐
    └──→ BM25 Retrieval   (top-15)  ─┤ RRF Score Fusion → top-20
                                      ↓
                               Reranker (bge-reranker-v2-m3)
                                      ↓
                               Context top-3 → LLM
```
*RRF = Reciprocal Rank Fusion*


## Stage 1 — Dense Retrieval

The query is embedded using `gte-multilingual-base` (same model as ingestion — this is mandatory for consistent vector space). Qdrant performs approximate nearest-neighbour search using the HNSW index and returns **top-15 candidates**, filtered by the L1 category label:

    POST /collections/telecom_kb/points/search
    {
      "vector": [0.23, -0.87, ...],        // 768-d query embedding
      "filter": { "must": [
        { "key": "category", "match": { "value": "fiber_modem" } }
      ]},
      "limit": 15
    }

The category filter runs *inside* the HNSW traversal — not as post-filtering. This is a Qdrant-specific advantage that maintains full recall within the target category.

## Stage 2 — BM25 Sparse Retrieval

A BM25 retriever runs over the same category partition using LlamaIndex's `BM25Retriever`, also returning **top-15 candidates**. BM25 excels at exact keyword matches — important for Arabic, where a user typing شبكة> (network) may phrase it differently from the KB document. The two result sets are fused using **Reciprocal Rank Fusion (RRF)**, producing a combined top-20 list.

## Stage 3 — Reranking

The top-20 fused candidates are passed to the cross-encoder `bge-reranker-v2-m3`. The reranker scores each `(query, chunk)` pair jointly — unlike bi-encoders which embed them separately — producing a more accurate relevance score. The output is the **top-3 chunks** that are passed as context to the LLM.

## Payload Filtering by Language

At query time, the detected language from L1 is used as an optional filter to prefer same-language chunks. If the user writes in Arabic, the retriever biases towards `language: "ar"` chunks. If no same-language chunks exceed the threshold, the filter is relaxed to all languages for that category.

# Abstract Pipeline — One User Query End-to-End

The following sequence traces a single user query from input to response, showing every transformation the data undergoes.


> **✅ Example**
>
> **Example query (French):** *"Le voyant LOS de mon modem clignote en rouge."*


1.  **Session fetch.** The API receives the query and the `session_id`. It fetches `{summary, last N turns}` from Redis. *Data state: raw string + session context.*

2.  **Language detection.** A lightweight classifier (or regex) detects French based on the presence of accent characters. *Data state: query + `language="fr"` + `category="fiber_modem"`.*

3.  **Query embedding.** The query string is fed into `gte-multilingual-base`, producing a 768-dimensional dense vector. *Data state: `float32[768]`.*

4.  **Parallel retrieval.** The dense vector is sent to Qdrant with `must: category=fiber_modem`. BM25 runs in parallel on the same partition. Each returns 15 candidates. *Data state: 30 candidate chunks with scores.*

5.  **Score fusion.** RRF combines the two ranked lists into a single top-20 list. *Data state: 20 ranked chunks.*

6.  **Reranking.** Each of the 20 `(query, chunk)` pairs is scored by `bge-reranker-v2-m3`. The top-3 are selected. *Data state: 3 chunks — the most relevant passages from the KB.*

7.  **Prompt assembly.** The API constructs the LLM prompt:

        System: You are a telecom support agent for Algeria Telecom.
                Answer only from the provided context. Language: French.

        Context:
        [Chunk 1]: ## LOS Light Blinking Red — The LOS indicator...
        [Chunk 2]: ## ONT Reset Procedure — To reset the ONT...
        [Chunk 3]: ## Fiber Cable Check — Inspect the SC/APC...

        Conversation history:
        <summary of older turns if any>
        User: Qu'est-ce que le LOS? (turn 3)
        Agent: Le LOS signifie... (turn 3)

        User: Le voyant LOS de mon modem clignote en rouge.

    *Data state: structured prompt ready for the LLM.*

8.  **LLM generation.** The prompt is sent to the LLM API (Phase 1) or to the local Qwen3-8B via Ollama (Phase 3). The model generates a context-grounded response. *Data state: natural language response string.*

9.  **Memory update — dual write.** The new `(query, response)` pair is written to **Postgres first** (insert into `messages`). Then Redis is updated: the turn is appended to `session:{id}:history`. If `len(history) > K`, the summarisation trigger fires: summary written to `sessions.summary` in Postgres, Redis summary key updated, oldest turns evicted from Redis cache (not from Postgres). *Data state: permanent record in Postgres; fast cache in Redis.*

10. **Response delivery and feedback.** The response is returned and printed to the console. L4 feedback prompt follows (`Was this helpful? [y/n]`). Feedback is written to the `feedback` table in Postgres (permanent) and mirrored to `reward_log.jsonl` (console-phase convenience). *Data state: reward row committed to Postgres.*

# Conversation Memory Design

## The Core Principle — Redis is Not Persistence


> **⚠️ Important**
>
> **Redis is a cache. PostgreSQL is the source of truth.**
>
> Redis holds fast, in-memory copies of active session data with a TTL. If Redis goes down, restarts, or a key expires, **no data is lost** because PostgreSQL holds the permanent record. Every write goes to Postgres first, then Redis is updated as a cache. Reads hit Redis first; on a cache miss the API fetches from Postgres and re-warms the cache. Nothing is ever stored exclusively in Redis.


## Read / Write Data Flow

1.  **Read path.** API receives request with `session_id`. Check Redis for `session:{id}:history`. If hit → use it directly. If miss → query `messages` table in Postgres, load last K turns, write them into Redis with TTL, continue.

2.  **Write path.** After every turn, the API writes the new message row to Postgres *first*. Then it updates the Redis cache. If the Redis write fails, the data is safe in Postgres — the next read will re-warm it.

3.  **Summarisation.** When `len(history) > K`, the LLM generates a summary. The summary is written to the `sessions` table in Postgres (`summary` column) *and* to `session:{id}:summary` in Redis. Old turns are not deleted from Postgres — they remain queryable for the reward model and audit.

## PostgreSQL Schema

All three tables are active from Phase 1.

    -- One row per conversation session
    CREATE TABLE sessions (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        created_at  TIMESTAMP DEFAULT now(),
        updated_at  TIMESTAMP DEFAULT now(),
        language    VARCHAR(5),        -- 'en', 'fr', 'ar'
        category    VARCHAR(50),       -- last detected L1 category
        summary     TEXT               -- LLM-generated summary of compressed turns
    );

    -- One row per message (user or assistant)
    CREATE TABLE messages (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        session_id  UUID REFERENCES sessions(id) ON DELETE CASCADE,
        role        VARCHAR(10) NOT NULL,  -- 'user' | 'assistant'
        content     TEXT        NOT NULL,
        timestamp   TIMESTAMP DEFAULT now(),
        layer_path  VARCHAR(30),           -- 'L1->L2->L3->L4->L5'
        chunks_used JSONB                  -- top-3 KB chunk IDs used for this turn
    );

    -- One row per L4 feedback event
    CREATE TABLE feedback (
        id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        message_id  UUID REFERENCES messages(id),
        session_id  UUID REFERENCES sessions(id),
        helpful     BOOLEAN,
        ujcs_score  FLOAT,
        reward      FLOAT,
        timestamp   TIMESTAMP DEFAULT now()
    );

    -- Indexes for common read patterns
    CREATE INDEX idx_messages_session ON messages(session_id, timestamp DESC);
    CREATE INDEX idx_feedback_session  ON feedback(session_id);

## Redis Key Schema

Redis keys mirror what is in Postgres for the *active* session only. TTLs are short by design — Postgres is always recoverable.

| Redis key | TTL | Content |
|---|---|---|
| `session:{id}:history` | 2 hours | JSON list of last K turns |
| `session:{id}:summary` | 24 hours | LLM-generated summary string |
| `session:{id}:meta` | 2 hours | `{language, category}` dict |


## Memory Layers — Complete Picture

| Layer | Store | Scope | Content |
|---|---|---|---|
| Active cache | Redis | 2h TTL | Last K turns + summary (fast access) |
| Session truth | Postgres | Permanent | All sessions, all turns, summaries |
| Reward events | Postgres | Permanent | L4 feedback: helpful, UJCS, reward |
| Console log | `.jsonl` | Phase 1 only | Human-readable mirror of `feedback` table |


## Summarisation Trigger

When `len(history) > K` (default K = 10 turns):

1.  Extract the oldest 5 turns from the history list.

2.  Call the LLM API with a summarisation prompt: *"Summarise the following support conversation in 2 sentences, preserving the key issue and resolution status."*

3.  **Write the summary to Postgres** (`sessions.summary`) — source of truth.

4.  Update the Redis summary key.

5.  Remove the 5 oldest turns from the Redis history key (they remain in Postgres).

6.  Continue with `{summary + remaining 5 turns}`.

# Model Adapter Design

The model adapter is a single abstraction layer that decouples the rest of the codebase from any specific LLM provider. It is the **only file that changes** when the API key is replaced by a local model.

    # apps/rag/src/llm_adapter.py

    class BaseLLMAdapter:
        def complete(self, system: str, messages: list[dict]) -> str:
            raise NotImplementedError

    class OpenAIAdapter(BaseLLMAdapter):
        """Phase 1: API key, any OpenAI-compatible endpoint."""
        def complete(self, system, messages):
            # calls api.openai.com or any compatible URL
            ...

    class OllamaAdapter(BaseLLMAdapter):
        """Phase 3: local Qwen3-8B via Ollama."""
        def complete(self, system, messages):
            # calls localhost:11434
            ...

    # config.py
    ADAPTER = os.getenv("LLM_ADAPTER", "openai")  # change to "ollama" for Phase 3

Every service that needs LLM generation (L3 response, L5 summarisation) imports only `BaseLLMAdapter`. The concrete implementation is injected at startup from the environment variable.

# Evaluation Strategy

## Retrieval Quality

Retrieval quality is measured using RAGAS metrics on a golden evaluation set of 50 hand-labelled query-answer pairs (10 per major category):

| Metric | What it measures | Target |
|---|---|---|
| Context Recall | Were the relevant chunks retrieved? | >0.80 |
| Context Precision | Are the retrieved chunks actually relevant? | >0.75 |
| Answer Faithfulness | Is the answer grounded in the retrieved chunks? | >0.85 |
| Answer Relevance | Does the answer address the question? | >0.80 |


## Reward Storage — Postgres + JSONL

Every interaction writes a row to the `feedback` table in Postgres (the authoritative record) and mirrors it to `reward_log.jsonl` (console-phase human-readable log). The JSONL file is dropped in Phase 2 when the FastAPI layer makes Postgres directly queryable.

    -- Postgres INSERT (authoritative)
    INSERT INTO feedback (message_id, session_id, helpful, ujcs_score, reward)
    VALUES ('uuid-...', 'uuid-...', true, 0.87, 0.92);

    -- JSONL mirror (Phase 1 console only)
    {"turn": 4, "session": "abc123", "category": "fiber_modem",
     "language": "fr", "ujcs": 0.87, "reward": 0.92, "feedback": "y",
     "top3_chunks": ["los_blinking.md#1", "ont_reset.md#3", "..."],
     "latency_ms": 1240}

The `feedback` table is the **ground truth** for reward model retraining (Phase 5) and the continuous improvement loop defined in the April 13 meeting. The JSONL is a convenience view of the same data.

# Expansion Roadmap

| Phase | Name | What changes |
|---|---|---|
| 1 | Console simulation | Full pipeline in Python terminal. API key for LLM. Qdrant + PostgreSQL + Redis all running via Docker. JSONL mirrors Postgres feedback table. |
| 2 | FastAPI wrapper | `POST /query`, `GET /session/{id}`, `POST /ingest` added. Pipeline code unchanged. |
| 3 | Local model | `LLM_ADAPTER=ollama` in `.env`. Fine-tuned Qwen3-8B served via Ollama. Zero other changes. |
| 4 | Frontend | React chat UI. Thumbs up/down replaces console `y/n`. L4 reward moves server-side. |
| 5 | Reward model retraining | `reward_log.jsonl` feeds XLM-RoBERTa RM retraining. Continuous improvement loop closes. |


# Known Risks and Mitigations

| Risk | Symptom | Mitigation |
|---|---|---|
| Language drift | Arabic queries return poor French chunks | Prefer `language` payload filter; relax only if no same-language result exceeds threshold |
| Mid-section chunking | Answer misses key context | `MarkdownNodeParser` for structured docs; 80-token overlap for plain text |
| Silent Qdrant failures | Missing vectors, no error | Log all upsert responses; run ingestion health check after each batch |
| Redis key expiry | Session appears lost | API always falls back to Postgres on Redis miss; data never lost |
| Context window overflow | Very long sessions fail | Summarisation trigger at K=10 turns; hard truncation at 4096 tokens as fallback |
| BM25 instability | BM25 crashes on unusual input | Wrap in `try/except`; fall back to dense-only retrieval (same pattern as previous project) |
| Reranker latency | Response >3s on slow hardware | Cap reranker input at top-20; disable reranker in dev via `RERANKER=false` env var |


# Summary


> **ℹ️ Note**
>
> **Decisions locked by this document:**
>
> -   **Embedding:** `gte-multilingual-base` — free, local, multilingual (EN/FR/AR), encoder-only.
>
> -   **Vector store:** Qdrant (Docker) — hybrid dense+sparse, payload filtering inside HNSW.
>
> -   **Retrieval:** Three-stage — dense (top-15) + BM25 (top-15) → RRF fusion (top-20) → reranker (top-3).
>
> -   **Reranker:** `bge-reranker-v2-m3` — multilingual cross-encoder, replaces the English-only model from the previous project.
>
> -   **Orchestration:** LlamaIndex — `QueryFusionRetriever` + `MarkdownNodeParser`.
>
> -   **Memory — Redis:** Speed cache only. TTL-managed. Falls back to Postgres on miss. Never the source of truth.
>
> -   **Memory — PostgreSQL:** Source of truth. Three tables: `sessions`, `messages`, `feedback`. Active from Phase 1. Never lost on restart.
>
> -   **LLM:** Model adapter pattern — API key in Phase 1, Ollama/Qwen3-8B in Phase 3, one env var to swap.
>
> -   **Chunking:** `MarkdownNodeParser` for structured KB; `SentenceSplitter(400, 80)` for plain text.
>
> -   **Evaluation:** RAGAS golden set (50 queries) + live `reward_log.jsonl` telemetry.


---
*P26 — ENSIA 2025/2026 |RL Module |RAG Strategy Document |May 2026*