from __future__ import annotations

import asyncio
import hashlib
import json
import shutil
from collections import OrderedDict, defaultdict
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any
from uuid import uuid4

import faiss
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.db.models import DocumentRecord, KnowledgeBase, utc_now
from app.schemas.kb import DocumentOut, KBOut, KBSearchHit, RetrievalMode
from app.services.retrieval import Snapshot, load_snapshot, rank, stamp, tokenize
from app.services.document_parser import parse_document, split_text
from app.services.llm_service import embed_texts, rerank_documents

class KnowledgeBaseService:
    """Manages SQLite metadata + JSON chunk store + FAISS vector index + BM25/RRF/Rerank search."""

    def __init__(self, *, cache_size: int | None = None) -> None:
        self.cache_size = get_settings().kb_cache_size if cache_size is None else max(0, cache_size)
        self._cache: OrderedDict[str, Snapshot] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def _kb_path(self, kb_id: str) -> Path:
        return get_settings().kb_dir / kb_id

    def _chunks_path(self, kb_id: str) -> Path:
        return self._kb_path(kb_id) / "chunks.json"

    def _vectors_path(self, kb_id: str) -> Path:
        return self._kb_path(kb_id) / "vectors.npy"

    def _faiss_path(self, kb_id: str) -> Path:
        return self._kb_path(kb_id) / "index.faiss"

    def _raw_dir(self, kb_id: str) -> Path:
        return self._kb_path(kb_id) / "raw"

    def _load_chunks(self, kb_id: str) -> list[dict[str, Any]]:
        path = self._chunks_path(kb_id)
        if not path.exists():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def _save_store(self, kb_id: str, chunks: list[dict[str, Any]], vectors: np.ndarray | None) -> None:
        kb_dir = self._kb_path(kb_id)
        kb_dir.mkdir(parents=True, exist_ok=True)
        self._chunks_path(kb_id).write_text(
            json.dumps(chunks, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        faiss_path = self._faiss_path(kb_id)
        vec_path = self._vectors_path(kb_id)

        if vectors is None or vectors.size == 0 or len(chunks) == 0:
            if faiss_path.exists():
                faiss_path.unlink()
            if vec_path.exists():
                vec_path.unlink()
            return

        arr = np.ascontiguousarray(vectors, dtype=np.float32)
        np.save(vec_path, arr)
        index = faiss.IndexFlatIP(arr.shape[1])
        index.add(arr)
        # Use serialize_index + Path.write_bytes to support non-ASCII/Chinese Windows paths
        serialized = faiss.serialize_index(index)
        faiss_path.write_bytes(serialized.tobytes())

    def _load_vectors(self, kb_id: str) -> np.ndarray | None:
        path = self._vectors_path(kb_id)
        if not path.exists():
            return None
        arr = np.load(path)
        return np.ascontiguousarray(arr, dtype=np.float32)

    # ---------- CRUD ----------

    def list_kbs(self, db: Session) -> list[KBOut]:
        kbs = db.scalars(select(KnowledgeBase).order_by(KnowledgeBase.created_at.desc())).all()
        result: list[KBOut] = []
        for kb in kbs:
            docs = kb.documents
            result.append(
                KBOut(
                    id=kb.id,
                    name=kb.name,
                    description=kb.description,
                    embedding_model=kb.embedding_model,
                    document_count=len(docs),
                    total_chunks=sum(d.chunk_count for d in docs),
                    created_at=kb.created_at,
                    updated_at=kb.updated_at,
                )
            )
        return result

    def get_kb_by_id(self, db: Session, kb_id: str) -> KnowledgeBase:
        kb = db.get(KnowledgeBase, kb_id)
        if not kb:
            raise AppError("知识库不存在", status_code=404, code="KB_NOT_FOUND")
        return kb

    def get_kb_by_name(self, db: Session, kb_name: str) -> KnowledgeBase | None:
        return db.scalar(select(KnowledgeBase).where(KnowledgeBase.name == kb_name))

    def create_kb(self, db: Session, name: str, description: str = "") -> KBOut:
        clean_name = name.strip()
        if self.get_kb_by_name(db, clean_name):
            raise AppError(f"知识库 '{clean_name}' 已存在", status_code=409, code="KB_EXISTS")

        kb = KnowledgeBase(
            name=clean_name,
            description=description.strip(),
            embedding_model=get_settings().embedding_model,
        )
        db.add(kb)
        db.commit()
        db.refresh(kb)

        kb_dir = self._kb_path(kb.id)
        kb_dir.mkdir(parents=True, exist_ok=True)
        self._raw_dir(kb.id).mkdir(parents=True, exist_ok=True)
        self._save_store(kb.id, [], None)

        return KBOut(
            id=kb.id,
            name=kb.name,
            description=kb.description,
            embedding_model=kb.embedding_model,
            document_count=0,
            total_chunks=0,
            created_at=kb.created_at,
            updated_at=kb.updated_at,
        )

    def update_kb(self, db: Session, kb_id: str, description: str) -> KBOut:
        kb = self.get_kb_by_id(db, kb_id)
        kb.description = description.strip()
        kb.updated_at = utc_now()
        db.commit()
        db.refresh(kb)
        return KBOut(
            id=kb.id,
            name=kb.name,
            description=kb.description,
            embedding_model=kb.embedding_model,
            document_count=len(kb.documents),
            total_chunks=sum(d.chunk_count for d in kb.documents),
            created_at=kb.created_at,
            updated_at=kb.updated_at,
        )

    async def delete_kb(self, db: Session, kb_id: str) -> None:
        kb = self.get_kb_by_id(db, kb_id)
        async with self._locks[kb.id]:
            kb_dir = self._kb_path(kb.id)
            if kb_dir.exists():
                shutil.rmtree(kb_dir, ignore_errors=True)
            self._cache.pop(kb.id, None)
            db.delete(kb)
            db.commit()

    def list_documents(self, db: Session, kb_id: str) -> list[DocumentOut]:
        kb = self.get_kb_by_id(db, kb_id)
        return [
            DocumentOut(
                id=d.id,
                kb_id=d.kb_id,
                filename=d.filename,
                file_size=d.file_size,
                chunk_count=d.chunk_count,
                chunk_size=d.chunk_size,
                chunk_overlap=d.chunk_overlap,
                status=d.status,
                error_message=d.error_message,
                created_at=d.created_at,
            )
            for d in kb.documents
        ]

    # ---------- Ingestion ----------

    def _commit_index(self, db: Session, kb: KnowledgeBase, chunks: list[dict], vectors: np.ndarray | None):
        """Called under the per-KB lock. Restore the last files on a write/commit failure."""
        if len(chunks) != (len(vectors) if vectors is not None else 0):
            raise AppError("知识库片段和向量数量不一致，已停止更新。", code="INDEX_MISMATCH")
        files = [self._chunks_path(kb.id), self._vectors_path(kb.id), self._faiss_path(kb.id)]
        kb.updated_at = utc_now()
        with TemporaryDirectory(dir=self._kb_path(kb.id)) as tmp:
            backups = {}
            try:
                db.flush()
                for path in files:
                    backup = path.replace(Path(tmp) / path.name) if path.exists() else None
                    backups[path] = backup
                self._save_store(kb.id, chunks, vectors)
                db.commit()
            except Exception:
                db.rollback()
                for path, backup in backups.items():
                    if backup:
                        backup.replace(path)
                    else:
                        path.unlink(missing_ok=True)
                raise
        self._cache.pop(kb.id, None)
        db.expire(kb, ["documents"])

    async def add_document(
        self,
        db: Session,
        kb_id: str,
        filename: str,
        content_bytes: bytes,
        chunk_size: int = 400,
        chunk_overlap: int = 60,
        embed_fn=embed_texts,
    ) -> DocumentOut:
        kb = self.get_kb_by_id(db, kb_id)
        file_hash = hashlib.sha256(content_bytes).hexdigest()
        if kb.embedding_model != get_settings().embedding_model:
            raise AppError("当前向量模型与建库模型不同，请切回原模型或新建知识库。", code="MODEL_MISMATCH")
        chunk_overlap = max(0, min(chunk_overlap, chunk_size // 2))

        existing = db.scalar(
            select(DocumentRecord).where(
                DocumentRecord.kb_id == kb.id,
                DocumentRecord.file_hash == file_hash,
            )
        )
        if existing:
            raise AppError(
                f"文件 '{filename}' 与已有文档 '{existing.filename}' 内容完全相同，已跳过重复入库。",
                status_code=409,
                code="DUPLICATE_DOCUMENT",
            )

        doc_id = uuid4().hex
        safe_name = Path(filename).name
        raw_dir = self._raw_dir(kb.id)
        raw_dir.mkdir(parents=True, exist_ok=True)
        saved_path = raw_dir / f"{doc_id}_{safe_name}"
        saved_path.write_bytes(content_bytes)

        try:
            text = await asyncio.to_thread(parse_document, saved_path)
            text_chunks = split_text(text, chunk_size=chunk_size, chunk_overlap=chunk_overlap)
            if not text_chunks:
                raise AppError(f"文件 '{safe_name}' 未提取到有效文本内容。", status_code=400, code="EMPTY_DOCUMENT")

            new_vectors = await embed_fn(text_chunks)
            if new_vectors.ndim != 2 or new_vectors.shape[0] != len(text_chunks):
                raise AppError("Embedding 返回维度异常。", status_code=502, code="EMBEDDING_SHAPE_ERROR")

            async with self._locks[kb.id]:
                # The KB may have been deleted or the same file uploaded during embedding.
                if not db.scalar(select(KnowledgeBase.id).where(KnowledgeBase.id == kb_id)):
                    raise AppError("知识库已被删除。", status_code=404, code="KB_NOT_FOUND")
                if db.scalar(select(DocumentRecord.id).where(
                    DocumentRecord.kb_id == kb_id, DocumentRecord.file_hash == file_hash
                )):
                    raise AppError("该文档已入库。", status_code=409, code="DUPLICATE_DOCUMENT")
                existing_chunks = self._load_chunks(kb.id)
                existing_vectors = self._load_vectors(kb.id)

                if existing_vectors is not None and existing_vectors.size > 0:
                    if existing_vectors.shape[1] != new_vectors.shape[1]:
                        raise AppError(
                            f"向量维度不匹配（现有 {existing_vectors.shape[1]}，新模型 {new_vectors.shape[1]}），"
                            "请确认 EMBEDDING_MODEL 配置与知识库创建时一致。",
                            status_code=400,
                            code="EMBEDDING_DIM_MISMATCH",
                        )
                    combined_vectors = np.vstack([existing_vectors, new_vectors])
                else:
                    combined_vectors = new_vectors

                for idx, chunk_text in enumerate(text_chunks):
                    existing_chunks.append(
                        {
                            "chunk_id": f"{doc_id}_{idx}",
                            "doc_id": doc_id,
                            "filename": safe_name,
                            "chunk_index": idx,
                            "content": chunk_text,
                        }
                    )

                record = DocumentRecord(
                    id=doc_id,
                    kb_id=kb.id,
                    filename=safe_name,
                    file_size=len(content_bytes),
                    file_hash=file_hash,
                    chunk_count=len(text_chunks),
                    chunk_size=chunk_size,
                    chunk_overlap=chunk_overlap,
                    status="ready",
                )
                db.add(record)
                self._commit_index(db, kb, existing_chunks, combined_vectors)

            return DocumentOut(
                id=record.id,
                kb_id=record.kb_id,
                filename=record.filename,
                file_size=record.file_size,
                chunk_count=record.chunk_count,
                chunk_size=record.chunk_size,
                chunk_overlap=record.chunk_overlap,
                status=record.status,
                error_message=record.error_message,
                created_at=record.created_at,
            )
        except (Exception, asyncio.CancelledError):
            db.rollback()
            saved_path.unlink(missing_ok=True)
            raise

    async def delete_document(self, db: Session, kb_id: str, doc_id: str) -> None:
        kb = self.get_kb_by_id(db, kb_id)
        doc = db.scalar(
            select(DocumentRecord).where(DocumentRecord.id == doc_id, DocumentRecord.kb_id == kb.id)
        )
        if not doc:
            raise AppError("文档不存在", status_code=404, code="DOC_NOT_FOUND")

        async with self._locks[kb.id]:
            chunks = self._load_chunks(kb.id)
            vectors = self._load_vectors(kb.id)
            if vectors is None or len(vectors) != len(chunks):
                raise AppError("知识库索引不完整，已停止删除。", code="INDEX_MISMATCH")

            keep_indices = [i for i, c in enumerate(chunks) if c.get("doc_id") != doc_id]
            new_chunks = [chunks[i] for i in keep_indices]
            new_vectors = vectors[keep_indices] if keep_indices else None
            raw_file = self._raw_dir(kb.id) / f"{doc_id}_{doc.filename}"
            db.delete(doc)
            self._commit_index(db, kb, new_chunks, new_vectors)
            raw_file.unlink(missing_ok=True)

    # ---------- Hybrid Search (FAISS + BM25 + RRF + Optional Rerank) ----------

    async def _snapshot(self, kb_id: str, mode: RetrievalMode) -> Snapshot | None:
        # Share the write lock so a burst of requests builds each index only once.
        async with self._locks[kb_id]:
            version = (stamp(self._chunks_path(kb_id)), stamp(self._faiss_path(kb_id)))
            if not version[0] or (mode != "bm25" and not version[1]):
                self._cache.pop(kb_id, None)
                return None
            old = self._cache.get(kb_id)
            if old is not None and old.version != version:
                self._cache.pop(kb_id)
                old = None
            if old is not None and old.supports(mode):
                self._cache.move_to_end(kb_id)
                return old
            snapshot = await asyncio.to_thread(load_snapshot, self._kb_path(kb_id), version, mode, old)
            if not snapshot.chunks:
                return None
            if self.cache_size:
                self._cache[kb_id] = snapshot
                self._cache.move_to_end(kb_id)
                while len(self._cache) > self.cache_size:
                    self._cache.popitem(last=False)
            return snapshot

    async def candidates(
        self, db: Session, query: str, *, kb_name: str | None = None,
        top_k: int = 5, mode: RetrievalMode = "hybrid", embed_fn=embed_texts,
    ) -> list[dict[str, Any]]:
        """Return the same unrounded candidate pool for production rerank and offline evaluation."""
        if kb_name and kb_name.strip():
            kb = self.get_kb_by_name(db, kb_name.strip())
            if not kb:
                raise AppError(f"未找到名称为 '{kb_name}' 的知识库", status_code=404, code="KB_NOT_FOUND")
            targets = [kb]
        else:
            targets = list(db.scalars(select(KnowledgeBase)).all())

        if mode != "bm25":
            compatible = [kb for kb in targets if kb.embedding_model == get_settings().embedding_model]
            if targets and not compatible:
                raise AppError("向量模型与建库模型不一致，请切回原模型或重新建库。", code="MODEL_MISMATCH")
            targets = [kb for kb in compatible if self._faiss_path(kb.id).exists()]
        if not targets:
            return []

        vector = await embed_fn([query]) if mode != "bm25" else None
        tokens = await asyncio.to_thread(tokenize, query) if mode != "vector" else []
        candidates = []
        for kb in targets:
            snapshot = await self._snapshot(kb.id, mode)
            if snapshot is not None:
                candidates.extend(await asyncio.to_thread(rank, snapshot, kb.name, vector, tokens, mode, top_k))
        candidates.sort(key=lambda item: item["score"], reverse=True)
        return candidates[:max(top_k * 3, 12)]

    async def search(
        self, db: Session, query: str, *, kb_name: str | None = None,
        top_k: int = 5, use_rerank: bool = True, embed_fn=embed_texts,
        mode: RetrievalMode = "hybrid",
    ) -> list[KBSearchHit]:
        shortlist = await self.candidates(db, query, kb_name=kb_name, top_k=top_k, mode=mode, embed_fn=embed_fn)
        if not shortlist:
            return []

        if use_rerank and mode == "hybrid":
            reranked = await rerank_documents(query=query, documents=[c["content"] for c in shortlist], top_n=top_k)
            if reranked:
                indices = [i for i, _ in reranked]
                if (len(indices) == len(set(indices)) == min(top_k, len(shortlist))
                        and all(0 <= i < len(shortlist) and np.isfinite(score) for i, score in reranked)):
                    return [
                        KBSearchHit(**{**shortlist[i], "score": round(score, 4),
                                       "retrieval_method": "hybrid_rrf+rerank"})
                        for i, score in reranked
                    ]
        return [KBSearchHit(**{**item, "score": round(item["score"], 4)}) for item in shortlist[:top_k]]


kb_service = KnowledgeBaseService()
