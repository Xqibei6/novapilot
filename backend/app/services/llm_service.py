from __future__ import annotations

import logging
import httpx
import numpy as np
from langchain_openai import ChatOpenAI
from openai import AsyncOpenAI

from app.core.config import get_settings
from app.core.exceptions import AppError, provider_error

logger = logging.getLogger(__name__)


def _require_api_key(api_key: str, service_name: str) -> str:
    cleaned = (api_key or "").strip()
    if not cleaned or cleaned == "your-llm-api-key-here":
        raise AppError(
            f"尚未配置 {service_name} API Key，请在项目根目录的 .env 文件中设置后重启或重试。",
            status_code=400,
            code="API_KEY_MISSING",
        )
    return cleaned


def create_chat_model(
    *,
    temperature: float | None = None,
    max_tokens: int | None = None,
    streaming: bool = True,
) -> ChatOpenAI:
    settings = get_settings()
    api_key = _require_api_key(settings.llm_api_key, "LLM")
    return ChatOpenAI(
        model=settings.llm_model,
        api_key=api_key,
        base_url=settings.llm_base_url,
        temperature=settings.llm_temperature if temperature is None else temperature,
        max_tokens=settings.llm_max_tokens if max_tokens is None else max_tokens,
        timeout=settings.llm_timeout,
        streaming=streaming,
    )


async def embed_texts(texts: list[str]) -> np.ndarray:
    """Batch-embed texts via OpenAI-compatible Embeddings API and return L2-normalized float32 matrix."""
    if not texts:
        return np.empty((0, 0), dtype=np.float32)

    settings = get_settings()
    api_key = _require_api_key(settings.effective_embedding_api_key, "Embedding")
    client = AsyncOpenAI(
        api_key=api_key,
        base_url=settings.effective_embedding_base_url,
        timeout=settings.llm_timeout,
    )

    batch_size = settings.embedding_batch_size
    all_vectors: list[list[float]] = []

    try:
        for i in range(0, len(texts), batch_size):
            batch = [t.replace("\x00", " ").strip() or " " for t in texts[i : i + batch_size]]
            resp = await client.embeddings.create(
                model=settings.embedding_model,
                input=batch,
            )
            # Ensure order matches input indices
            ordered = sorted(resp.data, key=lambda item: item.index)
            all_vectors.extend([item.embedding for item in ordered])
    except Exception as exc:
        logger.warning("Embedding request failed: %s", type(exc).__name__)
        raise provider_error(exc, "向量模型") from exc
    finally:
        await client.close()

    arr = np.asarray(all_vectors, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] != len(texts) or not arr.size or not np.isfinite(arr).all():
        raise AppError("向量模型返回数据异常。", status_code=502, code="EMBEDDING_SHAPE_ERROR")
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return arr / norms


async def rerank_documents(
    query: str,
    documents: list[str],
    top_n: int,
) -> list[tuple[int, float]] | None:
    """Optional Reranker API call (compatible with SiliconFlow / Jina / Cohere format)."""
    settings = get_settings()
    if not settings.rerank_model.strip() or not documents:
        return None

    api_key = settings.effective_rerank_api_key.strip()
    if not api_key or api_key == "your-llm-api-key-here":
        return None

    payload = {
        "model": settings.rerank_model,
        "query": query,
        "documents": documents,
        "top_n": min(top_n, len(documents)),
    }
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    try:
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(settings.rerank_base_url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            results = data.get("results", [])
            ranked: list[tuple[int, float]] = []
            for item in results:
                idx = int(item["index"])
                score = float(item.get("relevance_score", item.get("score", 0.0)))
                ranked.append((idx, score))
            return ranked if ranked else None
    except Exception as exc:
        logger.warning("Rerank failed, falling back to RRF scores: %s", exc)
        return None
