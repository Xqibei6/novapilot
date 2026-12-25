from __future__ import annotations

from langchain_core.tools import StructuredTool, ToolException
from app.core.exceptions import AppError
from pydantic import BaseModel, Field

from app.agent.context import AgentRunContext
from app.db.database import SessionLocal
from app.schemas.chat import SourceItem
from app.services.kb_service import kb_service


class KBSearchInput(BaseModel):
    query: str = Field(..., description="要在知识库中检索的问题或关键词")
    kb_name: str = Field(
        default="",
        description="目标知识库名称；如果不确定或希望跨全部知识库检索，请留空字符串",
    )
    top_k: int = Field(default=5, ge=1, le=10, description="返回的相关片段数量")


def make_knowledge_search_tool(ctx: AgentRunContext) -> StructuredTool:
    async def _search_kb(query: str, kb_name: str = "", top_k: int = 5) -> str:
        db = SessionLocal()
        try:
            hits = await kb_service.search(
                db,
                query=query,
                kb_name=kb_name.strip() or None,
                top_k=top_k,
                use_rerank=True,
            )
        except AppError as exc:
            raise ToolException(f"知识库检索失败：{exc.message}") from exc
        except Exception as exc:
            raise ToolException("知识库检索失败，请检查索引和模型配置。") from exc
        finally:
            db.close()

        if not hits:
            scope = f"知识库 '{kb_name}'" if kb_name.strip() else "所有本地知识库"
            return f"在{scope}中未检索到与 '{query}' 相关的内容。如果属于公开信息，可尝试使用 web_search 工具。"

        parts: list[str] = [f"共检索到 {len(hits)} 条相关知识片段："]
        for idx, hit in enumerate(hits, start=1):
            ctx.add_source(
                SourceItem(
                    source_type="kb",
                    title=hit.filename,
                    kb_name=hit.kb_name,
                    snippet=hit.content[:220],
                    score=hit.score,
                )
            )
            parts.append(
                f"[{idx}] 来源：{hit.kb_name} / {hit.filename}（片段 #{hit.chunk_index}，相关度 {hit.score}）\n"
                f"{hit.content}"
            )
        return "\n\n".join(parts)

    return StructuredTool.from_function(
        coroutine=_search_kb,
        name="search_knowledge_base",
        description=(
            "检索用户本地维护的专属知识库（支持 FAISS 向量 + BM25 中文关键词混合检索）。"
            "当用户询问私有文档、项目资料或知识库目录中提到的领域问题时优先使用。"
        ),
        args_schema=KBSearchInput,
    )
