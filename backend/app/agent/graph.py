from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode

from app.agent.context import AgentRunContext
from app.agent.tools.registry import build_tools
from app.core.config import get_settings
from app.services.llm_service import create_chat_model

logger = logging.getLogger(__name__)


class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], add_messages]
    steps: int


def build_agent_graph(
    *,
    ctx: AgentRunContext,
    temperature: float | None = None,
    max_tokens: int | None = None,
    enabled_tools: list[str] | None = None,
):
    settings = get_settings()
    tools = build_tools(ctx, enabled_tools=enabled_tools)
    llm = create_chat_model(temperature=temperature, max_tokens=max_tokens, streaming=True)
    llm_bound = llm.bind_tools(tools) if tools else llm
    tool_node = ToolNode(tools) if tools else None
    max_steps = settings.agent_max_steps

    async def call_model(state: AgentState) -> dict[str, Any]:
        # Reserve the last step for an answer, rather than discarding a pending call.
        model = llm if state.get("steps", 0) + 1 >= max_steps else llm_bound
        response = await model.ainvoke(state["messages"])
        return {
            "messages": [response],
            "steps": state.get("steps", 0) + 1,
        }

    def should_continue(state: AgentState) -> str:
        if not tools or state.get("steps", 0) >= max_steps:
            return END
        last_msg = state["messages"][-1]
        if isinstance(last_msg, AIMessage) and last_msg.tool_calls:
            return "tools"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("agent", call_model)
    if tool_node is not None:
        graph.add_node("tools", tool_node)
        graph.add_conditional_edges("agent", should_continue, {"tools": "tools", END: END})
        graph.add_edge("tools", "agent")
    else:
        graph.add_edge("agent", END)

    graph.set_entry_point("agent")
    return graph.compile()


def _extract_text_from_chunk(chunk: Any) -> str:
    content = getattr(chunk, "content", "")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") == "text":
                parts.append(str(item.get("text", "")))
        return "".join(parts)
    return ""


async def stream_agent_events(
    *,
    ctx: AgentRunContext,
    system_prompt: str,
    history: list[dict[str, str]],
    query: str,
    temperature: float | None = None,
    max_tokens: int | None = None,
    enabled_tools: list[str] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run LangGraph agent and yield normalized SSE event dicts."""
    app = build_agent_graph(
        ctx=ctx,
        temperature=temperature,
        max_tokens=max_tokens,
        enabled_tools=enabled_tools,
    )

    lc_messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
    for item in history:
        if item["role"] == "user":
            lc_messages.append(HumanMessage(content=item["content"]))
        elif item["role"] == "assistant":
            lc_messages.append(AIMessage(content=item["content"]))
    lc_messages.append(HumanMessage(content=query))

    tool_start_times: dict[str, float] = {}

    async for event in app.astream_events(
        {"messages": lc_messages, "steps": 0},
        config={"recursion_limit": 2 * get_settings().agent_max_steps + 2},
        version="v2",
    ):
        kind = event.get("event", "")
        run_id = str(event.get("run_id", ""))

        if kind == "on_chat_model_stream":
            chunk = event.get("data", {}).get("chunk")
            text = _extract_text_from_chunk(chunk)
            if text:
                yield {"event": "token", "data": {"content": text}}

        elif kind == "on_tool_start":
            tool_name = event.get("name", "unknown_tool")
            raw_input = event.get("data", {}).get("input", {})
            args = raw_input if isinstance(raw_input, dict) else {"input": str(raw_input)}
            tool_start_times[run_id] = time.perf_counter()
            yield {
                "event": "tool_start",
                "data": {
                    "call_id": run_id,
                    "tool_name": tool_name,
                    "args": args,
                },
            }

        elif kind == "on_tool_end":
            tool_name = event.get("name", "unknown_tool")
            output_obj = event.get("data", {}).get("output", "")
            output_text = getattr(output_obj, "content", str(output_obj))
            started = tool_start_times.pop(run_id, None)
            duration_ms = int((time.perf_counter() - started) * 1000) if started else 0
            preview = output_text if len(output_text) <= 500 else output_text[:500] + "…"
            yield {
                "event": "tool_end",
                "data": {
                    "call_id": run_id,
                    "tool_name": tool_name,
                    "output_preview": preview,
                    "duration_ms": duration_ms,
                    "status": "error" if getattr(output_obj, "status", None) == "error" else "success",
                },
            }

        elif kind == "on_tool_error":
            tool_name = event.get("name", "unknown_tool")
            err = event.get("data", {}).get("error", "工具执行出错")
            started = tool_start_times.pop(run_id, None)
            duration_ms = int((time.perf_counter() - started) * 1000) if started else 0
            yield {
                "event": "tool_end",
                "data": {
                    "call_id": run_id,
                    "tool_name": tool_name,
                    "output_preview": str(err)[:500],
                    "duration_ms": duration_ms,
                    "status": "error",
                },
            }
