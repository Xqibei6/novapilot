from __future__ import annotations

import asyncio
import struct
from io import BytesIO

import numpy as np
import pytest
import pymupdf
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.agent.context import AgentRunContext
from app.agent.tools.registry import build_tools
from app.core.config import Settings
from app.core.exceptions import AppError
from app.db.database import SessionLocal
from app.main import create_app
from app.services.document_parser import split_text
from app.services.kb_service import kb_service
from app.services.file_service import file_service
from app.services.session_service import session_service
from app.agent.tools.code_interpreter import make_code_interpreter_tool


@pytest.fixture
def client():
    with TestClient(create_app()) as c:
        yield c


def test_cross_provider_keys():
    settings = Settings(llm_base_url="https://chat.example/v1", llm_api_key="test",
                        embedding_base_url="https://vector.example/v1", embedding_api_key="",
                        rerank_base_url="https://vector.example/rerank", rerank_api_key="")
    assert not settings.effective_embedding_api_key
    assert not settings.effective_rerank_api_key
    settings.embedding_base_url = ""
    assert settings.effective_embedding_api_key == "test"
    assert settings.effective_embedding_base_url == settings.llm_base_url


def test_chunk_size_and_overlap():
    text = "".join(chr(0x4e00 + i) for i in range(832))
    pieces = split_text(text, 100, 20)
    assert all(0 < len(p) <= 100 for p in pieces)
    assert all(a[-20:] == b[:20] for a, b in zip(pieces, pieces[1:]))
    assert pieces[0] + "".join(p[20:] for p in pieces[1:]) == text


def test_files_and_failed_replacement(client):
    doc = Document()
    doc.add_paragraph("会议测试")
    word = BytesIO()
    doc.save(word)
    book = Workbook()
    book.active.append(["数值"])
    book.active.append([314])
    excel = BytesIO()
    book.save(excel)
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((40, 45), "PDF-test")
        pdf_bytes = pdf.tobytes()
    sid = client.post("/api/v1/sessions", json={}).json()["id"]
    path = f"/api/v1/sessions/{sid}/attachments"
    items = [
        ("说明.docx", word.getvalue(), "会议测试"),
        ("统计.xlsx", excel.getvalue(), "314"),
        ("例子.pdf", pdf_bytes, "PDF-test"),
        ("中文.csv", "名称,数值\n北京,4".encode("gbk"), "北京"),
        ("设置.json", b'{"weight":1}', "weight"),
        ("代码.py", b"print(18)", "18"),
    ]
    result = client.post(path, files=[("files", (name, body)) for name, body, _ in items])
    assert result.status_code == 200
    for output, (_, _, expected) in zip(result.json(), items, strict=True):
        assert expected in output["preview_text"]
    assert client.post(path, files={"files": ("统计.xlsx", b"bad")}).status_code == 400
    assert client.post(path, files={"files": ("bad.exe", b"test")}).status_code == 400
    with SessionLocal() as db:
        assert "314" in file_service.read_attachment_slice(db, sid, "统计.xlsx")
        assert not (file_service.get_workspace_dir(sid) / "bad.exe").exists()
    assert client.delete(f"/api/v1/sessions/{sid}").is_success


def test_legacy_excel(tmp_path):
    from app.services.document_parser import parse_document

    # BIFF2: workbook header, column name, one integer cell and EOF.
    def record(tag, data):
        return struct.pack("<HH", tag, len(data)) + data

    path = tmp_path / "旧版.xls"
    path.write_bytes(
        record(9, struct.pack("<HH", 2, 16))
        + record(4, struct.pack("<HH3xB", 0, 0, 5) + b"value")
        + record(2, struct.pack("<HH3xH", 1, 0, 314))
        + record(10, b"")
    )
    assert "314" in parse_document(path)


async def vectors(chunks):
    return np.ones((len(chunks), 2), dtype=np.float32)


async def test_concurrent_ingest_and_rollback(monkeypatch):
    with SessionLocal() as a, SessionLocal() as b:
        kb = kb_service.create_kb(a, "并发样例")
        barrier = asyncio.Barrier(2)

        async def delayed(chunks):
            await barrier.wait()
            return await vectors(chunks)

        results = await asyncio.gather(*(
            kb_service.add_document(db, kb.id, "same.txt", b"same", embed_fn=delayed)
            for db in (a, b)
        ), return_exceptions=True)
        assert sum(isinstance(x, AppError) and x.code == "DUPLICATE_DOCUMENT" for x in results) == 1
        docs = kb_service.list_documents(a, kb.id)
        assert len(docs) == 1
        before = kb_service._load_chunks(kb.id)
        assert len(before) == 1

        def fail():
            raise RuntimeError("commit failed")

        with monkeypatch.context() as patch:
            patch.setattr(a, "commit", fail)
            with pytest.raises(RuntimeError, match="commit failed"):
                await kb_service.add_document(a, kb.id, "other.txt", b"other", embed_fn=vectors)
            with pytest.raises(RuntimeError, match="commit failed"):
                await kb_service.delete_document(a, kb.id, docs[0].id)
        assert kb_service._load_chunks(kb.id) == before
        assert len(kb_service._load_vectors(kb.id)) == 1
        hits = await kb_service.search(a, "same", kb_name=kb.name, use_rerank=False, embed_fn=vectors)
        assert hits[0].doc_id == docs[0].id
        await kb_service.delete_kb(a, kb.id)


async def test_tool_error_status_and_no_leaked_key():
    tools = {t.name: t for t in build_tools(AgentRunContext("errors"))}
    for name, args in [
        ("read_session_file", {"filename": "missing.txt"}),
        ("get_weather", {"city": "  "}),
        ("code_interpreter", {"code": "import subprocess"}),
        ("code_interpreter", {"code": "raise ValueError('bad input')"}),
        ("search_knowledge_base", {"query": "query", "kb_name": "missing"}),
    ]:
        result = await tools[name].ainvoke({"type": "tool_call", "id": "test", "name": name, "args": args})
        assert result.status == "error"
    assert "中文" in await tools["code_interpreter"].ainvoke({"code": "print('中文')"})


def test_chat_error_and_deleted_session(client, monkeypatch):
    from app.api import chat
    from app.core.config import get_settings

    assert client.get("/api/v1/does-not-exist").status_code == 404
    path = "/api/v1/chat/stream"
    assert client.post(path, json={"query": "x", "conversation_id": "missing"}).status_code == 404
    monkeypatch.setattr(get_settings(), "llm_api_key", "")
    assert "API_KEY_MISSING" in client.post(path, json={"query": "x"}).text

    async def interrupted(**kwargs):
        yield {"event": "token", "data": {"content": "partial"}}
        raise RuntimeError("private server details")

    monkeypatch.setattr(chat, "stream_agent_events", interrupted)
    response = client.post(path, json={"query": "x", "enabled_tools": []}).text
    assert "event: error" in response and "event: done" not in response
    assert "private server details" not in response


def test_history_after_cancellation():
    with SessionLocal() as db:
        conv = session_service.create_session(db, "history")
        for role, text in [("user", "Q1"), ("assistant", "A1"), ("user", "stopped")]:
            session_service.add_message(db, conv, role, text)
        assert session_service.get_recent_history(db, conv.id, 1) == [
            {"role": "user", "content": "Q1"}, {"role": "assistant", "content": "A1"}
        ]


async def test_cancel_python():
    ctx = AgentRunContext("cancel-test")
    work = file_service.get_workspace_dir(ctx.conversation_id)
    tool = make_code_interpreter_tool(ctx)
    task = asyncio.create_task(tool.ainvoke({"code": "import time\ntime.sleep(20)"}))
    for _ in range(100):
        if list(work.glob("_novapilot_run_*.py")):
            break
        await asyncio.sleep(0.03)
    assert list(work.glob("_novapilot_run_*.py"))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    for _ in range(100):
        if not list(work.glob("_novapilot_run_*.py")):
            break
        await asyncio.sleep(0.03)
    assert not list(work.glob("_novapilot_run_*.py"))


async def test_optional_rerank_and_fallback(monkeypatch):
    import httpx
    from app.core.config import get_settings
    from app.services.llm_service import rerank_documents

    settings = get_settings()
    monkeypatch.setattr(settings, "rerank_model", "fixture")
    monkeypatch.setattr(settings, "rerank_api_key", "fixture")
    monkeypatch.setattr(settings, "rerank_base_url", "https://rerank.invalid/")

    async def rank(self, url, **kwargs):
        assert kwargs["json"]["top_n"] == 1
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"results": [{"index": 1, "relevance_score": 0.8}]})

    async def unavailable(*args, **kwargs):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx.AsyncClient, "post", rank)
    assert await rerank_documents("q", ["a", "b"], 1) == [(1, 0.8)]
    monkeypatch.setattr(httpx.AsyncClient, "post", unavailable)
    assert await rerank_documents("q", ["a", "b"], 1) is None
