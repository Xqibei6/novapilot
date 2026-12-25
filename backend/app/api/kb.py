from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.orm import Session

from app.core.exceptions import AppError
from app.db.database import get_db
from app.schemas.kb import (
    DocumentOut,
    KBCreateRequest,
    KBOut,
    KBSearchHit,
    KBSearchRequest,
    KBUpdateRequest,
)
from app.services.kb_service import kb_service

router = APIRouter(prefix="/knowledge-bases", tags=["Knowledge Bases"])


@router.get("", response_model=list[KBOut])
def list_knowledge_bases(db: Session = Depends(get_db)):
    return kb_service.list_kbs(db)


@router.post("", response_model=KBOut)
def create_knowledge_base(req: KBCreateRequest, db: Session = Depends(get_db)):
    return kb_service.create_kb(db, name=req.name, description=req.description)


@router.patch("/{kb_id}", response_model=KBOut)
def update_knowledge_base(kb_id: str, req: KBUpdateRequest, db: Session = Depends(get_db)):
    return kb_service.update_kb(db, kb_id=kb_id, description=req.description)


@router.delete("/{kb_id}")
async def delete_knowledge_base(kb_id: str, db: Session = Depends(get_db)):
    await kb_service.delete_kb(db, kb_id=kb_id)
    return {"message": "知识库已删除"}


@router.get("/{kb_id}/documents", response_model=list[DocumentOut])
def list_documents(kb_id: str, db: Session = Depends(get_db)):
    return kb_service.list_documents(db, kb_id=kb_id)


@router.post("/{kb_id}/documents")
async def upload_documents(
    kb_id: str,
    files: list[UploadFile] = File(...),
    chunk_size: int = Form(400, ge=100, le=2000),
    chunk_overlap: int = Form(60, ge=0, le=500),
    db: Session = Depends(get_db),
):
    succeeded: list[dict] = []
    failed: list[dict] = []

    for file in files:
        fname = file.filename or "untitled.txt"
        content = await file.read()
        try:
            doc = await kb_service.add_document(
                db,
                kb_id=kb_id,
                filename=fname,
                content_bytes=content,
                chunk_size=chunk_size,
                chunk_overlap=chunk_overlap,
            )
            succeeded.append(doc.model_dump(mode="json"))
        except AppError as exc:
            failed.append({"filename": fname, "error": exc.message})
        except Exception:
            db.rollback()
            failed.append({"filename": fname, "error": "入库失败，请检查存储目录、文件和索引状态。"})

    return {"succeeded": succeeded, "failed": failed}


@router.delete("/{kb_id}/documents/{doc_id}")
async def delete_document(kb_id: str, doc_id: str, db: Session = Depends(get_db)):
    await kb_service.delete_document(db, kb_id=kb_id, doc_id=doc_id)
    return {"message": "文档已从知识库删除"}


@router.post("/search", response_model=list[KBSearchHit])
async def search_knowledge_bases(req: KBSearchRequest, db: Session = Depends(get_db)):
    return await kb_service.search(
        db,
        query=req.query,
        kb_name=req.kb_name,
        top_k=req.top_k,
        use_rerank=req.use_rerank,
        mode=req.mode,
    )
