from __future__ import annotations

import asyncio
import logging
import httpx
from ddgs import DDGS
from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, Field

from app.agent.context import AgentRunContext
from app.core.config import get_settings
from app.schemas.chat import SourceItem

logger = logging.getLogger(__name__)


class WebSearchInput(BaseModel):
    query: str = Field(..., description="要搜索的关键词或问题")
    max_results: int = Field(default=5, ge=1, le=10, description="返回结果数量")


async def _search_tavily(query: str, max_results: int, api_key: str) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "search_depth": "basic",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "title": r.get("title", ""),
                "url": r.get("url", ""),
                "snippet": r.get("content", ""),
            }
            for r in data.get("results", [])
        ]


async def _search_serpapi(query: str, max_results: int, api_key: str) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(
            "https://serpapi.com/search",
            params={"q": query, "api_key": api_key, "engine": "baidu", "rn": max_results},
        )
        resp.raise_for_status()
        data = resp.json()
        organic = data.get("organic_results", [])
        return [
            {
                "title": r.get("title", ""),
                "url": r.get("link", ""),
                "snippet": r.get("snippet", ""),
            }
            for r in organic[:max_results]
        ]


def _search_ddgs_sync(query: str, max_results: int) -> list[dict[str, str]]:
    with DDGS() as ddgs:
        results = ddgs.text(query, max_results=max_results) or []
        return [
            {
                "title": r.get("title", ""),
                "url": r.get("href", "") or r.get("url", ""),
                "snippet": r.get("body", "") or r.get("snippet", ""),
            }
            for r in results
        ]


def make_web_search_tool(ctx: AgentRunContext) -> StructuredTool:
    async def _web_search(query: str, max_results: int = 5) -> str:
        settings = get_settings()
        results: list[dict[str, str]] = []
        provider = "DuckDuckGo"

        if settings.tavily_api_key.strip():
            try:
                results = await _search_tavily(query, max_results, settings.tavily_api_key.strip())
                provider = "Tavily"
            except Exception as exc:
                logger.warning("Tavily search failed, trying fallback: %s", exc)

        if not results and settings.serpapi_api_key.strip():
            try:
                results = await _search_serpapi(query, max_results, settings.serpapi_api_key.strip())
                provider = "SerpApi"
            except Exception as exc:
                logger.warning("SerpApi search failed, trying fallback: %s", type(exc).__name__)

        if not results:
            try:
                results = await asyncio.to_thread(_search_ddgs_sync, query, max_results)
                provider = "DuckDuckGo"
            except Exception as exc:
                logger.warning("DDGS web search failed: %s", exc)
                raise ToolException("联网搜索失败，请检查网络或配置备用搜索服务。") from exc

        if not results:
            return f"未搜索到与 '{query}' 相关的网页结果。"

        formatted: list[str] = [f"联网搜索结果（引擎：{provider}）："]
        for idx, item in enumerate(results, start=1):
            title = item["title"] or "无标题"
            url = item["url"]
            snippet = item["snippet"]
            ctx.add_source(
                SourceItem(
                    source_type="web",
                    title=title,
                    snippet=snippet[:200],
                    url=url or None,
                )
            )
            formatted.append(f"[{idx}] {title}\n链接：{url}\n摘要：{snippet}")

        return "\n\n".join(formatted)

    return StructuredTool.from_function(
        coroutine=_web_search,
        name="web_search",
        description="通过互联网搜索引擎查找最新资讯、实时事件、公开资料或本地知识库中没有的信息。",
        args_schema=WebSearchInput,
    )
