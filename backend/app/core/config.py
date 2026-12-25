from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root: d:\demo\AI私人助手
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(DEFAULT_ENV_FILE), ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # LLM configuration (OpenAI-compatible)
    llm_base_url: str = Field(default="https://api.siliconflow.cn/v1")
    llm_api_key: str = Field(default="")
    llm_model: str = Field(default="Qwen/Qwen2.5-72B-Instruct")
    llm_temperature: float = Field(default=0.5, ge=0.0, le=2.0)
    llm_max_tokens: int = Field(default=2048, ge=64, le=16384)
    llm_timeout: int = Field(default=90, ge=10, le=300)

    # Embedding configuration (OpenAI-compatible)
    embedding_base_url: str = Field(default="")
    embedding_api_key: str = Field(default="")
    embedding_model: str = Field(default="BAAI/bge-large-zh-v1.5")
    embedding_batch_size: int = Field(default=32, ge=1, le=256)
    kb_cache_size: int = Field(default=4, ge=0, le=128)

    # Optional Reranker configuration
    rerank_base_url: str = Field(default="https://api.siliconflow.cn/v1/rerank")
    rerank_api_key: str = Field(default="")
    rerank_model: str = Field(default="")

    # Optional External Tool API Keys (all have free fallbacks)
    tavily_api_key: str = Field(default="")
    serpapi_api_key: str = Field(default="")
    seniverse_api_key: str = Field(default="")

    # Server & Runtime
    server_host: str = Field(default="127.0.0.1")
    server_port: int = Field(default=8000)
    storage_dir: str = Field(default="./storage")
    code_interpreter_timeout: int = Field(default=30, ge=5, le=120)
    agent_max_steps: int = Field(default=8, ge=2, le=20)
    log_level: str = Field(default="INFO")

    def _key_for(self, base_url: str, key: str) -> str:
        if key.strip():
            return key.strip()
        target, source = urlsplit(base_url), urlsplit(self.llm_base_url)
        if target.netloc and (target.scheme, target.netloc) == (source.scheme, source.netloc):
            return self.llm_api_key
        return ""

    @property
    def effective_embedding_api_key(self) -> str:
        return self._key_for(self.effective_embedding_base_url, self.embedding_api_key)

    @property
    def effective_embedding_base_url(self) -> str:
        return self.embedding_base_url or self.llm_base_url

    @property
    def effective_rerank_api_key(self) -> str:
        return self._key_for(self.rerank_base_url, self.rerank_api_key)

    @property
    def storage_root(self) -> Path:
        p = Path(self.storage_dir)
        if not p.is_absolute():
            p = (PROJECT_ROOT / p).resolve()
        return p

    @property
    def db_path(self) -> Path:
        return self.storage_root / "novapilot.db"

    @property
    def kb_dir(self) -> Path:
        return self.storage_root / "knowledge_bases"

    @property
    def sessions_dir(self) -> Path:
        return self.storage_root / "sessions"

    @property
    def media_dir(self) -> Path:
        return self.storage_root / "media"

    def ensure_directories(self) -> None:
        for path in (self.storage_root, self.kb_dir, self.sessions_dir, self.media_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_directories()
    return settings
