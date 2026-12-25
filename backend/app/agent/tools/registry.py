from __future__ import annotations

from langchain_core.tools import StructuredTool

from app.agent.context import AgentRunContext
from app.agent.tools.code_interpreter import make_code_interpreter_tool
from app.agent.tools.datetime_tool import make_datetime_tool
from app.agent.tools.file_reader import make_file_reader_tool
from app.agent.tools.knowledge_search import make_knowledge_search_tool
from app.agent.tools.weather import make_weather_tool
from app.agent.tools.web_search import make_web_search_tool

TOOL_CATALOG = [
    {
        "name": "search_knowledge_base",
        "label": "本地知识库检索",
        "description": "FAISS 向量 + BM25 中文分词混合检索（支持可选 Rerank）",
        "default_enabled": True,
    },
    {
        "name": "web_search",
        "label": "互联网搜索",
        "description": "支持 Tavily / SerpApi，默认免费 DuckDuckGo 兜底",
        "default_enabled": True,
    },
    {
        "name": "code_interpreter",
        "label": "Python 代码解释器",
        "description": "在本机运行 Python 并自动出图。仅在信任输入内容时启用",
        "default_enabled": True,
    },
    {
        "name": "get_weather",
        "label": "实时天气查询",
        "description": "支持心知天气，默认免费 Open-Meteo 兜底（含 3 日预报）",
        "default_enabled": True,
    },
    {
        "name": "get_current_time",
        "label": "当前日期与时间",
        "description": "获取准确的本地时间、星期与时区",
        "default_enabled": True,
    },
    {
        "name": "read_session_file",
        "label": "会话大文件阅读器",
        "description": "按字符区间分页读取当前会话上传的大文档",
        "default_enabled": True,
    },
]


def build_tools(ctx: AgentRunContext, enabled_tools: list[str] | None = None) -> list[StructuredTool]:
    factories = {
        "search_knowledge_base": lambda: make_knowledge_search_tool(ctx),
        "web_search": lambda: make_web_search_tool(ctx),
        "code_interpreter": lambda: make_code_interpreter_tool(ctx),
        "get_weather": make_weather_tool,
        "get_current_time": make_datetime_tool,
        "read_session_file": lambda: make_file_reader_tool(ctx),
    }

    if enabled_tools is None:
        selected = list(factories.keys())
    else:
        selected = [name for name in enabled_tools if name in factories]

    tools = [factories[name]() for name in dict.fromkeys(selected)]
    for tool in tools:
        tool.handle_tool_error = True
        tool.handle_validation_error = "工具参数不正确，请根据参数定义修正后重试。"
    return tools
