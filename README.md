# NovaPilot · 基于 LangGraph 与混合 RAG 的私人 AI 助理

NovaPilot 是面向个人本机使用的 AI 助理，采用 FastAPI、LangGraph、SQLAlchemy、FAISS/BM25、React 19 和 TypeScript。Windows 用户可双击 **start.cmd** 启动，默认访问 [本机工作台](http://127.0.0.1:8000/)。

> **使用边界**　项目没有多用户鉴权，请保持仅监听本机。模型可能调用本机 Python 进程，AST 检查和超时机制无法限制所有文件及网络访问。处理不可信内容时，请在「参数与工具」中关闭代码解释器。会话附件的正文或预览会进入模型上下文，知识库入库和检索会向向量服务提交文本。请确认服务商和资料的使用范围。

---

## 检索评测

在「知识库管理 → 检索效果测试」切换纯向量、BM25 或混合检索。配置有效重排模型后，混合模式可选择重排。运行中的旧后端需重启才能加载新功能。

[300 题交互报告](frontend/public/retrieval-report.html) · [评测方法、失败案例与复现命令](backend/benchmarks/README.md) · [原始指标](backend/benchmarks/results/metrics.json)

本机合成数据实验中，纯向量、混合 RRF、混合加重排的 Recall@5 分别为 85.83%、91.83%、99.33%。100 片段、900 次配对实验中，本地检索 P50 从关闭缓存时的 9.74 ms 降至热缓存的 1.28 ms。指标不含网络与模型生成时间。设置 `KB_CACHE_SIZE=0` 可以关闭缓存。

## 核心特性与工程升级

相比常见的教学级 Demo，本项目在架构与实用性上做了以下系统级升级：

| 维度 | 常见教学 Demo | NovaPilot 实现 |
| :--- | :--- | :--- |
| **Agent 编排** | 旧版 ReAct 文本正则解析 `Final Answer:` | **LangGraph `StateGraph` + 原生 Tool Calling** + `astream_events` v2，结构化分离工具轨迹与打字机流 |
| **会话持久化** | 仅内存临时列表，刷新即丢失 | **SQLite (WAL 模式) 持久化多会话**，支持自动标题、重命名、删除、历史消息与工具轨迹回溯 |
| **知识库与 RAG** | 逐条 Embedding、Pickle 反序列化、无单文档管理 | **批量 Embedding** + `FAISS IndexFlatIP` + JSON 块存储（零 Pickle 风险）+ **BM25 (`jieba`) + RRF 融合 + 可选 Reranker** + SHA-256 去重 + 单文档无损删除 + 在线召回测试 |
| **代码解释器** | 共享工作目录 | 每个会话使用单独工作目录，Python 子进程支持 AST 检查、取消、超时终止及 Matplotlib 自动出图 |
| **外部工具体验** | 必须提前申请多个商业 API Key | **开箱即用**：默认集成免 Key 免费源（DuckDuckGo 联网搜索 + Open-Meteo 天气与 3 日预报），同时支持在 `.env` 配置 Tavily / SerpApi / 心知天气无缝升级 |
| **前端交互** | 基础 Gradio 表单 | **React + Vite + Tailwind 现代工作台**：左侧多会话栏、可折叠工具执行时间线、代码一键复制、图表点击放大、引用来源徽章、拖拽上传附件、中断生成 |

---

## 目录结构

```text
├── .env.example                 # 环境变量配置模板
├── start.cmd                    # 双击启动单端口工作台
├── start.ps1                    # Windows PowerShell 一键启动脚本 (dev / prod)
├── backend/                     # Python 3.12 后端 (uv 管理)
│   ├── pyproject.toml
│   ├── app/
│   │   ├── main.py              # FastAPI 入口、生命周期、静态图表与 SPA 托管
│   │   ├── core/                # pydantic-settings 配置、日志、统一异常
│   │   ├── db/                  # SQLAlchemy 2.0 ORM 模型 (KB/Doc/Conversation/Message/Attachment)
│   │   ├── schemas/             # Pydantic 请求与响应模型
│   │   ├── services/            # LLM/Embedding/Rerank、文档解析、Hybrid RAG、会话与附件服务
│   │   ├── agent/               # LangGraph StateGraph、动态 Prompt、6 大隔离工具
│   │   └── api/                 # /api/v1 REST & SSE 流式接口
│   └── tests/                   # pytest 单元测试与接口冒烟测试
└── frontend/                    # React 19 + TypeScript + Vite + Tailwind CSS v4
    └── src/
        ├── api/                 # 强类型 API 客户端与 SSE 解析器
        └── components/          # Sidebar / ChatWorkspace / MessageBubble / ToolTracePanel / KnowledgeManager / SettingsDrawer
```

---

## 快速开始

### 1. 配置环境变量

Windows 首次安装建议使用 uv、Python 3.12 和 Node.js 24（含 npm）。启动脚本会通过 uv 同步锁定的后端依赖，缺少前端工具时执行 npm ci。首次安装需要联网。已有 `.env` 时直接沿用，修改后需重启后端。

复制 `.env.example` 为 `.env`，填入你的 OpenAI 兼容 API Key（如硅基流动 SiliconFlow、DeepSeek、通义千问等）：

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

请设置账号可用且支持工具调用的对话模型。向量地址留空时沿用对话地址，仅同源服务可复用密钥。使用其他服务时单独填写 `EMBEDDING_BASE_URL` 和 `EMBEDDING_API_KEY`。更换向量模型需要重新建库或切回原模型。重排为可选项，跨服务使用时需独立配置 `RERANK_API_KEY`。

```env
LLM_BASE_URL=https://api.siliconflow.cn/v1
LLM_API_KEY=sk-xxxxxxxx
LLM_MODEL=Qwen/Qwen2.5-72B-Instruct
EMBEDDING_MODEL=BAAI/bge-large-zh-v1.5
```

### 2. 启动运行

**日常使用**　双击根目录的 `start.cmd`，等待工作台打开。保持启动窗口运行，用 Ctrl+C 停止。重复启动会复用本机已运行的 NovaPilot。需要更换端口时，在项目目录运行 `.\start.ps1 -Mode prod -Port 8010` 并访问对应端口。

**开发模式**　前后端热重载。已有后端时会复用该实例，只有新启动的开发后端提供热重载。
```powershell
.\start.ps1 -Mode dev
```
访问 `http://localhost:5173`。

**单端口模式**　FastAPI 托管构建后的前端。
```powershell
.\start.ps1 -Mode prod
```
访问 `http://127.0.0.1:8000`。

### 3. 运行自动化测试

后端测试在导入数据库模块前切换到临时存储。默认只跑离线测试。加上 `--live` 后会通过配置好的服务发送合成样本，可能产生模型费用。运行前请确认模型与地址正确。

```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider -q
# 可选，真实模型、知识库、工具、附件和图表
.\.venv\Scripts\python.exe -m pytest -p no:cacheprovider tests/test_live.py --live -v
Pop-Location

Push-Location frontend
npm.cmd test
npm.cmd run build
Pop-Location
```

### 4. 排查访问问题

- 本机工作台打不开时，检查启动窗口报错和 [服务健康状态](http://127.0.0.1:8000/api/v1/system/health)。5173 只用于开发模式。
- 首页正常但无法对话时，检查模型名称、密钥、额度和网络。配置状态只反映是否填写密钥。
- 打开「知识库管理」，选择知识库并使用「测试召回」，即可单独核对检索返回的文件名和正文。内容相同的文档在同一个库中只保留一份。
- 手动停止后，当前页面可见未完成内容。刷新后只显示已持久化的消息，下一轮模型上下文会略过未回答的问题。
