"""Read-only search snapshots. File changes invalidate all components of a snapshot."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path

import faiss
import jieba
import numpy as np
from rank_bm25 import BM25Okapi

from app.core.exceptions import AppError
from app.schemas.kb import RetrievalMode


def tokenize(text: str) -> list[str]:
    return [token.strip().lower() for token in jieba.lcut_for_search(text) if token.strip()]


def stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


@dataclass(frozen=True)
class Snapshot:
    version: tuple
    chunks: list[dict]
    dense: faiss.Index | None = None
    sparse: BM25Okapi | None = None

    def supports(self, mode: RetrievalMode) -> bool:
        return ((mode == "bm25" or self.dense is not None)
                and (mode == "vector" or self.sparse is not None))


def load_snapshot(directory: Path, version: tuple, mode: RetrievalMode, old: Snapshot | None) -> Snapshot:
    chunks = old.chunks if old else json.loads((directory / "chunks.json").read_text(encoding="utf-8"))
    dense = old.dense if old else None
    sparse = old.sparse if old else None
    if mode != "bm25" and dense is None:
        data = (directory / "index.faiss").read_bytes()
        dense = faiss.deserialize_index(np.frombuffer(data, dtype=np.uint8))
        if dense.ntotal != len(chunks):
            raise AppError("索引中的向量数与片段数不一致，请重新建库。", code="INDEX_MISMATCH")
    if mode != "vector" and sparse is None:
        tokens = [tokenize(c["content"]) for c in chunks]
        if any(tokens):
            sparse = BM25Okapi(tokens)
            # In a one- or two-chunk KB Okapi's IDF is <= 0 even for a unique
            # exact match. Use log(1 + odds) for these tiny corpora.
            if len(tokens) <= 2:
                for term in sparse.idf:
                    df = sum(term in freq for freq in sparse.doc_freqs)
                    sparse.idf[term] = math.log1p((len(tokens) - df + 0.5) / (df + 0.5))
    return Snapshot(version, chunks, dense, sparse)


def rank(snapshot: Snapshot, name: str, query_vec: np.ndarray | None, query_tokens: list[str],
         mode: RetrievalMode, top_k: int) -> list[dict]:
    """Run on a worker thread without holding the DB session or changing shared state."""
    chunks = snapshot.chunks
    fetch_n = min(max(top_k * 3, 10), len(chunks))
    dense, sparse = {}, {}
    if mode != "bm25":
        index = snapshot.dense
        if index is None or query_vec is None or index.d != query_vec.shape[1]:
            raise AppError("向量维度不匹配，请检查向量模型。", code="EMBEDDING_DIM_MISMATCH")
        scores, indices = index.search(query_vec, fetch_n)
        dense = {int(i): float(s) for i, s in zip(indices[0], scores[0]) if i >= 0}
    if mode != "vector" and query_tokens and snapshot.sparse is not None:
        scores = snapshot.sparse.get_scores(query_tokens)
        best = sorted(((i, float(s)) for i, s in enumerate(scores) if s > 0),
                      key=lambda x: x[1], reverse=True)[:fetch_n]
        sparse = dict(best)

    if mode == "hybrid":
        dense_rr = {i: 1 / (60 + pos) for pos, i in enumerate(dense, 1)}
        sparse_rr = {i: 1 / (60 + pos) for pos, i in enumerate(sparse, 1)}
        combined = {i: dense_rr.get(i, 0) + sparse_rr.get(i, 0)
                    for i in set(dense) | set(sparse)}
    else:
        combined = dense if mode == "vector" else sparse
    return [
        dict(kb_name=name, doc_id=chunks[i]["doc_id"], filename=chunks[i]["filename"],
             chunk_index=chunks[i]["chunk_index"], content=chunks[i]["content"],
             score=score, retrieval_method="hybrid_rrf" if mode == "hybrid" else mode)
        for i, score in combined.items()
    ]
