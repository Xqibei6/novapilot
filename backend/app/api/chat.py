from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from openai import OpenAIError
from sqlalchemy.orm import Session

from app.agent.context import AgentRunContext
from app.agent.graph import stream_agent_events
from app.agent.prompts import build_system_prompt
from app.core.exceptions import AppError, provider_error
from app.db.database import SessionLocal, get_db
from app.schemas.chat import ChatStreamRequest, ToolTraceItem
from app.services.session_service import session_service

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/chat", tags=["Chat"])


def _sse_pack(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@router.post("/stream")
async def chat_stream(req: ChatStreamRequest, db: Session = Depends(get_db)):
    conv = session_service.get_or_create_session(
        db,
        session_id=req.conversation_id,
        system_prompt=req.system_prompt,
    )
    if req.system_prompt and req.system_prompt.strip():
        conv.system_prompt = req.system_prompt.strip()
        db.commit()

    # Load trimmed history BEFORE saving current user query so query isn't duplicated
    history = session_service.get_recent_history(db, conv.id, max_turns=req.history_turns)
    full_system_prompt = build_system_prompt(db, conv.id, conv.system_prompt, req.enabled_tools)
    session_service.add_message(db, conv, role="user", content=req.query)
    conversation_id = conv.id
    conversation_title = conv.title
    db.close()  # Don't retain a SQLite connection during an external stream.

    async def event_generator() -> AsyncIterator[str]:
        ctx = AgentRunContext(conversation_id=conversation_id)
        accumulated_tokens: list[str] = []
        trace_map: dict[str, ToolTraceItem] = {}
        trace_order: list[str] = []

        yield _sse_pack(
            "session",
            {"conversation_id": conversation_id, "title": conversation_title},
        )

        try:
            async for evt in stream_agent_events(
                ctx=ctx,
                system_prompt=full_system_prompt,
                history=history,
                query=req.query,
                temperature=req.temperature,
                max_tokens=req.max_tokens,
                enabled_tools=req.enabled_tools,
            ):
                etype = evt["event"]
                payload = evt["data"]

                if etype == "token":
                    accumulated_tokens.append(payload["content"])
                    yield _sse_pack("token", payload)

                elif etype == "tool_start":
                    call_id = payload["call_id"]
                    trace = ToolTraceItem(
                        call_id=call_id,
                        tool_name=payload["tool_name"],
                        args=payload.get("args", {}),
                        status="running",
                    )
                    trace_map[call_id] = trace
                    trace_order.append(call_id)
                    yield _sse_pack("tool_start", payload)

                elif etype == "tool_end":
                    call_id = payload["call_id"]
                    if call_id in trace_map:
                        t = trace_map[call_id]
                        t.output_preview = payload.get("output_preview", "")
                        t.duration_ms = payload.get("duration_ms", 0)
                        t.status = payload.get("status", "success")
                    yield _sse_pack("tool_end", payload)

            final_text = "".join(accumulated_tokens).strip()
            if not final_text:
                if not (trace_order or ctx.artifacts):
                    raise AppError("模型没有返回正文，请增大输出 Token 上限或重试。", code="EMPTY_RESPONSE")
                final_text = "工具执行已结束，模型未返回文字说明。请查看工具记录。"
                yield _sse_pack("token", {"content": final_text})
            ordered_traces = [trace_map[cid] for cid in trace_order if cid in trace_map]

            if ctx.artifacts or ctx.sources:
                yield _sse_pack(
                    "artifacts",
                    {
                        "artifacts": [a.model_dump() for a in ctx.artifacts],
                        "sources": [s.model_dump() for s in ctx.sources],
                    },
                )

            save_db = SessionLocal()
            try:
                saved_conv = session_service.get_session(save_db, conversation_id)
                saved_msg = session_service.add_message(
                    save_db,
                    saved_conv,
                    role="assistant",
                    content=final_text,
                    tool_traces=ordered_traces,
                    artifacts=ctx.artifacts,
                    sources=ctx.sources,
                )
                msg_id = saved_msg.id
                saved_title = saved_conv.title
            finally:
                save_db.close()

            yield _sse_pack(
                "done",
                {
                    "message_id": msg_id,
                    "conversation_id": conversation_id,
                    "title": saved_title,
                },
            )

        except AppError as exc:
            yield _sse_pack("error", {"code": exc.code, "message": exc.message})
        except OpenAIError as exc:
            err = provider_error(exc, "对话模型")
            yield _sse_pack("error", {"code": err.code, "message": err.message})
        except Exception as exc:
            logger.error("Error during chat stream: %s", type(exc).__name__)
            yield _sse_pack(
                "error",
                {"code": "AGENT_RUNTIME_ERROR", "message": "对话执行失败，请稍后重试或检查服务日志。"},
            )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
