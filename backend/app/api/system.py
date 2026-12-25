from __future__ import annotations

from fastapi import APIRouter

from app.agent.tools.registry import TOOL_CATALOG
from app.core.config import get_settings

router = APIRouter(prefix="/system", tags=["System"])


@router.get("/health")
def health_check():
    return {"status": "ok", "service": "NovaPilot"}


@router.get("/config")
def get_public_config():
    settings = get_settings()
    llm_key_ok = bool(settings.llm_api_key.strip() and settings.llm_api_key.strip() != "your-llm-api-key-here")
    emb_key_ok = bool(
        settings.effective_embedding_api_key.strip()
        and settings.effective_embedding_api_key.strip() != "your-llm-api-key-here"
    )

    if settings.tavily_api_key.strip():
        web_provider = "Tavily"
    elif settings.serpapi_api_key.strip():
        web_provider = "SerpApi"
    else:
        web_provider = "DuckDuckGo (免 Key)"

    weather_provider = "心知天气" if settings.seniverse_api_key.strip() else "Open-Meteo (免 Key)"

    return {
        "llm_configured": llm_key_ok,
        "embedding_configured": emb_key_ok,
        "llm_model": settings.llm_model,
        "llm_base_url": settings.llm_base_url,
        "embedding_model": settings.embedding_model,
        "retrieval_modes": ["hybrid", "vector", "bm25"],
        "rerank_enabled": bool(settings.rerank_model.strip() and settings.effective_rerank_api_key.strip()
                               and settings.effective_rerank_api_key.strip() != "your-llm-api-key-here"),
        "rerank_model": settings.rerank_model or None,
        "web_search_provider": web_provider,
        "weather_provider": weather_provider,
        "default_temperature": settings.llm_temperature,
        "default_max_tokens": settings.llm_max_tokens,
        "tools": TOOL_CATALOG,
    }
