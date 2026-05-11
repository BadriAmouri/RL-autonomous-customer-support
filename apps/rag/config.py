"""Typed settings for the RAG service.

All configuration enters the codebase through `settings`. No module reads
environment variables directly; no module hard-codes hosts, ports, model
names, or credentials. (Blueprint §4, Rule 3 of the implementation prompt.)
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


# Repo root = two levels up from this file (apps/rag/config.py → repo root).
REPO_ROOT = Path(__file__).resolve().parents[2]
RAG_ROOT = Path(__file__).resolve().parent


class Settings(BaseSettings):
    # -- Postgres -------------------------------------------------------------
    postgres_user: str = "p26"
    postgres_password: str = "p26dev"
    postgres_db: str = "p26"
    postgres_host: str = "localhost"
    postgres_port: int = 5434
    database_url: str = Field(
        default="postgresql+psycopg://p26:p26dev@localhost:5434/p26",
    )

    # -- Redis ---------------------------------------------------------------
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_db: int = 0
    redis_url: str = "redis://localhost:6379/0"
    redis_ttl_history: int = 7200
    redis_ttl_summary: int = 86400

    # -- Qdrant --------------------------------------------------------------
    qdrant_host: str = "localhost"
    qdrant_port: int = 6333
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "telecom_kb"

    # -- Embedder / reranker --------------------------------------------------
    embedding_model: str = "Alibaba-NLP/gte-multilingual-base"
    embedding_dim: int = 768
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    reranker_enabled: bool = True

    # -- Retrieval tuning ----------------------------------------------------
    dense_top_k: int = 15
    bm25_top_k: int = 15
    rrf_top_k: int = 20
    final_top_k: int = 3

    # -- Chunking ------------------------------------------------------------
    chunk_size: int = 400
    chunk_overlap: int = 80

    # -- LLM adapter ---------------------------------------------------------
    llm_adapter: Literal["openai", "ollama"] = "openai"
    llm_model: str = "gpt-4o-mini"
    llm_api_base: str = "https://api.openai.com/v1"
    llm_api_key: str = "sk-replace-me"
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:8b"
    llm_temperature: float = 0.2
    llm_max_tokens: int = 1024

    # -- Memory --------------------------------------------------------------
    history_k_turns: int = 10

    # -- Paths (resolved relative to apps/rag/ when not absolute) ------------
    kb_dir: str = "data/kb"
    reward_log_path: str = "data/reward_log.jsonl"

    # -- Logging -------------------------------------------------------------
    log_level: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=str(REPO_ROOT / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # -- Derived helpers -----------------------------------------------------
    @property
    def kb_path(self) -> Path:
        p = Path(self.kb_dir)
        return p if p.is_absolute() else (RAG_ROOT / p).resolve()

    @property
    def reward_log_full_path(self) -> Path:
        p = Path(self.reward_log_path)
        return p if p.is_absolute() else (RAG_ROOT / p).resolve()

    @field_validator("log_level")
    @classmethod
    def _upper_log_level(cls, v: str) -> str:
        return v.upper()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


# Singleton — import this from anywhere.
settings = get_settings()


if __name__ == "__main__":
    import json

    print(json.dumps(settings.model_dump(), indent=2, default=str))
    print(f"\nkb_path           = {settings.kb_path}")
    print(f"reward_log_path   = {settings.reward_log_full_path}")
