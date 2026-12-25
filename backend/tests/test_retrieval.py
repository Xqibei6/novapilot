from __future__ import annotations

import asyncio
import importlib
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.db.database import SessionLocal
from app.main import create_app
from app.services.kb_service import KnowledgeBaseService
from benchmarks.dataset import RESULTS, digest, load_data
from benchmarks.metrics import aggregate, per_query


async def embed(texts):
    return np.array([[float("西瓜" in s), float("松鼠" in s)] for s in texts], dtype=np.float32)


def test_metrics():
    scores = per_query(["a", "b", "c", "d"], ["b", "d"])
    assert scores["mrr@5"] == 0.5 and scores["recall@3"] == 0.5
    assert scores["recall@5"] == 1 and scores["precision@5"] == 0.4
    assert scores["ndcg@5"] == pytest.approx((1/np.log2(3) + 1/np.log2(5)) / (1+1/np.log2(3)))
    assert per_query(["a"], ["a", "b"])["complete@5"] == 0
    assert not any(per_query([], ["a"]).values())
    with pytest.raises(ValueError):
        per_query(["a", "a"], ["a"])


def test_benchmark_replay():
    docs, cases = load_data()
    assert len(cases) == 300 and len(docs) == 100
    report = json.loads((RESULTS / "metrics.json").read_text(encoding="utf-8"))
    assert report["dataset"] == digest([docs, cases])
    rows = [json.loads(line) for line in (RESULTS / "rankings.jsonl").read_text(encoding="utf-8").splitlines()]
    for row, case in zip(rows, cases, strict=True):
        assert row["q"] == case["q"] and row["gold"] == case["gold"]
        assert row["hybrid"] == row["pool"][:5]
        assert set(row["reranked"]) <= set(row["pool"]) <= docs.keys()
    for mode, metrics in report["metrics"].items():
        assert aggregate(cases, [row[mode] for row in rows]) == metrics


async def test_cache_fill_invalidation_and_concurrency(monkeypatch):
    service = KnowledgeBaseService(cache_size=1)
    mod = importlib.import_module("app.services.kb_service")
    loader = mod.load_snapshot
    builds = []

    def track(*args):
        builds.append(args[0])
        return loader(*args)

    monkeypatch.setattr(mod, "load_snapshot", track)
    with SessionLocal() as db:
        kb = service.create_kb(db, "快照测试")
        one = await service.add_document(db, kb.id, "a.txt", "西瓜".encode(), embed_fn=embed)

        async def query():
            with SessionLocal() as reader:
                return await service.search(reader, "西瓜", kb_name=kb.name, embed_fn=embed, use_rerank=False)

        replies = await asyncio.gather(*(query() for _ in range(8)))
        assert len(builds) == 1 and all(reply[0].doc_id == one.id for reply in replies)
        await service.add_document(db, kb.id, "b.txt", "松鼠".encode(), embed_fn=embed)
        assert len(await query()) == 2 and len(builds) == 2
        await service.delete_document(db, kb.id, one.id)
        assert [x.filename for x in await query()] == ["b.txt"] and len(builds) == 3
        await service.delete_kb(db, kb.id)
        assert not service._cache


async def test_lru_cache_disabled_and_file_change():
    svc = KnowledgeBaseService(cache_size=1)
    with SessionLocal() as db:
        a, b = (svc.create_kb(db, name) for name in ("淘汰甲", "淘汰乙"))
        for kb in (a, b):
            await svc.add_document(db, kb.id, "note.txt", "西瓜".encode(), embed_fn=embed)
            await svc.search(db, "西瓜", kb_name=kb.name, mode="bm25")
            assert list(svc._cache) == [kb.id]
        old = svc._cache[b.id]
        path = svc._chunks_path(b.id)
        path.write_bytes(path.read_bytes() + b"\n")
        hits = await svc.search(db, "西瓜", kb_name=b.name, mode="bm25")
        assert hits and old is not svc._cache[b.id]
        uncached = KnowledgeBaseService(cache_size=0)
        assert hits == await uncached.search(db, "西瓜", kb_name=b.name, mode="bm25")
        assert not uncached._cache
        for kb in (a, b):
            await svc.delete_kb(db, kb.id)


async def test_modes_and_local_api_without_credentials(monkeypatch):
    svc = KnowledgeBaseService()
    with SessionLocal() as db:
        kb = svc.create_kb(db, "模式测试")
        for name in ("松鼠", "西瓜"):
            await svc.add_document(db, kb.id, name + ".txt", name.encode(), embed_fn=embed)
        hits = await svc.search(db, "西瓜", kb_name=kb.name, mode="vector", embed_fn=embed)
        assert hits[0].filename == "西瓜.txt" and hits[0].retrieval_method == "vector"
        assert svc._cache[kb.id].sparse is None
        monkeypatch.setattr(get_settings(), "embedding_model", "other")
        monkeypatch.setattr(get_settings(), "llm_api_key", "")
        monkeypatch.setattr(get_settings(), "embedding_api_key", "")
        with TestClient(create_app()) as client:
            body = {"query": "松鼠", "mode": "bm25", "kb_name": kb.name}
            path = "/api/v1/knowledge-bases/search"
            result = client.post(path, json=body)
            assert result.status_code == 200 and result.json()[0]["filename"] == "松鼠.txt"
            assert result.json()[0]["retrieval_method"] == "bm25"
            assert client.post(path, json={**body, "mode": "invalid"}).status_code == 422
        await svc.delete_kb(db, kb.id)


async def test_rerank_and_bad_indices_fallback(monkeypatch):
    svc = KnowledgeBaseService()
    mod = importlib.import_module("app.services.kb_service")
    with SessionLocal() as db:
        kb = svc.create_kb(db, "重排测试")
        for name in ("西瓜", "松鼠"):
            await svc.add_document(db, kb.id, name + ".txt", name.encode(), embed_fn=embed)

        async def reverse(**kwargs):
            return [(1, .95), (0, .1)]

        async def malformed(**kwargs):
            return [(0, .95), (0, .9)]

        monkeypatch.setattr(mod, "rerank_documents", reverse)
        hits = await svc.search(db, "西瓜", kb_name=kb.name, embed_fn=embed)
        assert hits[0].filename == "松鼠.txt" and hits[0].retrieval_method.endswith("+rerank")
        monkeypatch.setattr(mod, "rerank_documents", malformed)
        hits = await svc.search(db, "西瓜", kb_name=kb.name, embed_fn=embed)
        assert hits[0].filename == "西瓜.txt" and hits[0].retrieval_method == "hybrid_rrf"
        await svc.delete_kb(db, kb.id)
