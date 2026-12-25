from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.agent.context import AgentRunContext
from app.agent.tools.code_interpreter import make_code_interpreter_tool, validate_python_safety
from app.agent.tools.datetime_tool import make_datetime_tool
from app.core.config import get_settings
from app.db.database import SessionLocal, init_db
from app.main import create_app
from app.services.document_parser import parse_document, split_text
from app.services.kb_service import kb_service
from app.services.session_service import session_service


async def fake_embed_texts(texts: list[str]) -> np.ndarray:
    """Deterministic lightweight bag-of-trigrams embedding for offline unit tests."""
    dim = 64
    mat = np.zeros((len(texts), dim), dtype=np.float32)
    for row_idx, text in enumerate(texts):
        cleaned = text.strip().lower()
        for i in range(max(1, len(cleaned) - 1)):
            gram = cleaned[i : i + 2].encode("utf-8")
            bucket = int(hashlib.md5(gram).hexdigest(), 16) % dim
            mat[row_idx, bucket] += 1.0
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms = np.where(norms == 0, 1.0, norms)
    return mat / norms


@pytest.fixture(autouse=True)
def setup_db():
    get_settings().ensure_directories()
    init_db()


def test_document_parser_and_chinese_splitter(tmp_path: Path):
    sample = tmp_path / "sample.txt"
    text = "第一段：人工智能正在重塑软件工程。\n\n" + "这是一个用于测试中文递归切分器的长句子。" * 25
    sample.write_text(text, encoding="utf-8")

    parsed = parse_document(sample)
    assert "人工智能正在重塑软件工程" in parsed

    chunks = split_text(parsed, chunk_size=120, chunk_overlap=20)
    assert len(chunks) >= 3
    assert all(len(c) <= 180 for c in chunks)


@pytest.mark.asyncio
async def test_hybrid_rag_lifecycle_and_delete():
    db = SessionLocal()
    kb_name = "pytest_hybrid_kb"
    existing = kb_service.get_kb_by_name(db, kb_name)
    if existing:
        await kb_service.delete_kb(db, existing.id)

    try:
        kb = kb_service.create_kb(db, name=kb_name, description="用于测试 FAISS + BM25 RRF 混合检索")
        doc1 = await kb_service.add_document(
            db,
            kb_id=kb.id,
            filename="wukong.txt",
            content_bytes="黑神话悟空由游戏科学开发，主角被称为天命人，第一章关卡是黑风山，最终Boss为黑熊精。".encode("utf-8"),
            chunk_size=120,
            chunk_overlap=20,
            embed_fn=fake_embed_texts,
        )
        doc2 = await kb_service.add_document(
            db,
            kb_id=kb.id,
            filename="fastapi.txt",
            content_bytes="FastAPI 是一个现代高性能 Python Web 框架，原生支持异步协程和自动 OpenAPI 文档。".encode("utf-8"),
            chunk_size=120,
            chunk_overlap=20,
            embed_fn=fake_embed_texts,
        )

        assert doc1.chunk_count >= 1
        assert doc2.chunk_count >= 1

        # Hybrid search should rank wukong.txt first for "黑熊精"
        hits = await kb_service.search(
            db,
            query="黑风山的黑熊精",
            kb_name=kb_name,
            top_k=3,
            use_rerank=False,
            embed_fn=fake_embed_texts,
        )
        assert len(hits) >= 1
        assert hits[0].filename == "wukong.txt"
        assert hits[0].retrieval_method == "hybrid_rrf"

        # Single document deletion should rebuild FAISS index cleanly
        await kb_service.delete_document(db, kb.id, doc1.id)
        remaining_docs = kb_service.list_documents(db, kb.id)
        assert len(remaining_docs) == 1
        assert remaining_docs[0].filename == "fastapi.txt"

        hits_after = await kb_service.search(
            db,
            query="FastAPI 异步框架",
            kb_name=kb_name,
            top_k=3,
            use_rerank=False,
            embed_fn=fake_embed_texts,
        )
        assert len(hits_after) == 1
        assert hits_after[0].filename == "fastapi.txt"
    finally:
        kb_ref = kb_service.get_kb_by_name(db, kb_name)
        if kb_ref:
            await kb_service.delete_kb(db, kb_ref.id)
        db.close()


@pytest.mark.asyncio
async def test_code_interpreter_safety_and_chart_generation():
    assert validate_python_safety("import subprocess\nsubprocess.run(['dir'])") is not None
    assert validate_python_safety("import os\nos.system('echo hi')") is not None
    assert validate_python_safety("import math\nprint(math.sqrt(144))") is None

    db = SessionLocal()
    conv = session_service.create_session(db, title="code_test")
    try:
        ctx = AgentRunContext(conversation_id=conv.id)
        tool = make_code_interpreter_tool(ctx)

        code = """
import matplotlib.pyplot as plt
x = [1, 2, 3, 4]
y = [2, 4, 6, 8]
print("SUM:", sum(y))
plt.figure()
plt.plot(x, y)
plt.title("Test Chart")
plt.show()
"""
        output = await tool.ainvoke({"code": code})
        assert "SUM: 20" in output
        assert len(ctx.artifacts) == 1
        assert ctx.artifacts[0].type == "image"
        assert ctx.artifacts[0].url is not None
    finally:
        session_service.delete_session(db, conv.id)
        db.close()


def test_datetime_tool_and_api_smoke():
    dt_tool = make_datetime_tool()
    res = dt_tool.invoke({})
    assert "星期" in res

    app = create_app()
    with TestClient(app) as client:
        r_health = client.get("/api/v1/system/health")
        assert r_health.status_code == 200
        assert r_health.json()["status"] == "ok"

        r_cfg = client.get("/api/v1/system/config")
        assert r_cfg.status_code == 200
        cfg = r_cfg.json()
        assert "tools" in cfg and len(cfg["tools"]) == 6

        r_sess = client.post("/api/v1/sessions", json={"title": "API测试会话"})
        assert r_sess.status_code == 200
        sid = r_sess.json()["id"]

        r_rename = client.patch(f"/api/v1/sessions/{sid}", json={"title": "重命名会话"})
        assert r_rename.status_code == 200
        assert r_rename.json()["title"] == "重命名会话"

        r_del = client.delete(f"/api/v1/sessions/{sid}")
        assert r_del.status_code == 200
