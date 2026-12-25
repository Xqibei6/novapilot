from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile
from sqlalchemy.orm import Session

from app.db.database import get_db
from app.schemas.session import (
    AttachmentOut,
    SessionCreateRequest,
    SessionDetailOut,
    SessionRenameRequest,
    SessionSummaryOut,
)
from app.services.file_service import file_service
from app.services.session_service import session_service

router = APIRouter(prefix="/sessions", tags=["Sessions"])


@router.get("", response_model=list[SessionSummaryOut])
def list_sessions(db: Session = Depends(get_db)):
    return session_service.list_sessions(db)


@router.post("", response_model=SessionDetailOut)
def create_session(req: SessionCreateRequest, db: Session = Depends(get_db)):
    conv = session_service.create_session(db, title=req.title, system_prompt=req.system_prompt)
    return session_service.get_session_detail(db, conv.id)


@router.get("/{session_id}", response_model=SessionDetailOut)
def get_session(session_id: str, db: Session = Depends(get_db)):
    return session_service.get_session_detail(db, session_id)


@router.patch("/{session_id}", response_model=SessionSummaryOut)
def rename_session(session_id: str, req: SessionRenameRequest, db: Session = Depends(get_db)):
    return session_service.rename_session(db, session_id, title=req.title)


@router.delete("/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)):
    session_service.delete_session(db, session_id)
    return {"message": "会话已删除"}


@router.post("/{session_id}/attachments", response_model=list[AttachmentOut])
async def upload_attachments(
    session_id: str,
    files: list[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    saved: list[AttachmentOut] = []
    for file in files:
        content = await file.read()
        item = file_service.save_attachment(
            db,
            conversation_id=session_id,
            filename=file.filename or "untitled.txt",
            content_bytes=content,
        )
        saved.append(item)
    return saved


@router.delete("/{session_id}/attachments/{attachment_id}")
def delete_attachment(session_id: str, attachment_id: str, db: Session = Depends(get_db)):
    file_service.delete_attachment(db, conversation_id=session_id, attachment_id=attachment_id)
    return {"message": "附件已删除"}
