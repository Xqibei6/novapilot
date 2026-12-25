from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.db.models import SessionAttachment, utc_now
from app.schemas.session import AttachmentOut
from app.services.document_parser import parse_document
from app.services.session_service import session_service

INLINE_CHAR_BUDGET = 6000
PREVIEW_CHARS = 600


class FileService:
    def get_workspace_dir(self, conversation_id: str) -> Path:
        workspace = get_settings().sessions_dir / conversation_id / "workspace"
        workspace.mkdir(parents=True, exist_ok=True)
        return workspace

    def save_attachment(
        self,
        db: Session,
        conversation_id: str,
        filename: str,
        content_bytes: bytes,
    ) -> AttachmentOut:
        conv = session_service.get_session(db, conversation_id)
        safe_name = Path(filename).name
        workspace = self.get_workspace_dir(conv.id)
        target = workspace / safe_name
        if not safe_name or safe_name in {".", ".."} or ":" in safe_name:
            raise AppError("附件名称无效。", code="INVALID_FILENAME")
        # Validate before replacing a previous upload. Keep the same volume for atomic replace.
        with TemporaryDirectory(dir=workspace.parent) as temp:
            staged = Path(temp) / safe_name
            staged.write_bytes(content_bytes)
            parsed_text = parse_document(staged)
            staged.replace(target)
        preview = parsed_text[:PREVIEW_CHARS] + ("..." if len(parsed_text) > PREVIEW_CHARS else "")

        # Replace existing attachment record if same filename uploaded again
        existing = db.scalar(
            select(SessionAttachment).where(
                SessionAttachment.conversation_id == conv.id,
                SessionAttachment.filename == safe_name,
            )
        )
        if existing:
            existing.file_size = len(content_bytes)
            existing.char_count = len(parsed_text)
            existing.file_type = target.suffix.lower().lstrip(".")
            existing.preview_text = preview
            existing.stored_path = str(target)
            record = existing
        else:
            record = SessionAttachment(
                conversation_id=conv.id,
                filename=safe_name,
                stored_path=str(target),
                file_size=len(content_bytes),
                char_count=len(parsed_text),
                file_type=target.suffix.lower().lstrip("."),
                preview_text=preview,
            )
            db.add(record)

        conv.updated_at = utc_now()
        db.commit()
        db.refresh(record)

        return AttachmentOut(
            id=record.id,
            filename=record.filename,
            file_size=record.file_size,
            char_count=record.char_count,
            file_type=record.file_type,
            preview_text=record.preview_text,
            created_at=record.created_at,
        )

    def delete_attachment(self, db: Session, conversation_id: str, attachment_id: str) -> None:
        record = db.scalar(
            select(SessionAttachment).where(
                SessionAttachment.id == attachment_id,
                SessionAttachment.conversation_id == conversation_id,
            )
        )
        if not record:
            raise AppError("附件不存在", status_code=404, code="ATTACHMENT_NOT_FOUND")
        path = Path(record.stored_path)
        if path.exists():
            path.unlink(missing_ok=True)
        db.delete(record)
        db.commit()

    def build_attachments_prompt_context(self, db: Session, conversation_id: str) -> str:
        records = db.scalars(
            select(SessionAttachment)
            .where(SessionAttachment.conversation_id == conversation_id)
            .order_by(SessionAttachment.created_at.asc())
        ).all()
        if not records:
            return "（当前会话暂无上传附件）"

        total_chars = sum(r.char_count for r in records)
        lines: list[str] = []
        for r in records:
            lines.append(
                f"- 文件名: `{r.filename}` | 类型: `{r.file_type}` | 字符数: {r.char_count} "
                f"| 代码解释器中可直接通过相对路径 `./{r.filename}` 读取"
            )
            file_path = Path(r.stored_path)
            if total_chars <= INLINE_CHAR_BUDGET and file_path.exists():
                try:
                    full_text = parse_document(file_path)
                    lines.append(f"  完整内容：\n```\n{full_text}\n```")
                except Exception:
                    lines.append(f"  预览：\n{r.preview_text}")
            else:
                lines.append(f"  内容预览（如已启用附件阅读工具，可分段读取）：\n{r.preview_text}")
        return "\n".join(lines)

    def read_attachment_slice(
        self,
        db: Session,
        conversation_id: str,
        filename: str,
        start_char: int = 0,
        max_chars: int = 4000,
    ) -> str:
        safe_name = Path(filename).name
        record = db.scalar(
            select(SessionAttachment).where(
                SessionAttachment.conversation_id == conversation_id,
                SessionAttachment.filename == safe_name,
            )
        )
        if not record:
            raise AppError(f"未找到名为 '{filename}' 的会话附件。", code="ATTACHMENT_NOT_FOUND")
        file_path = Path(record.stored_path)
        if not file_path.exists():
            raise AppError(f"附件 '{filename}' 的本地文件已丢失。", code="ATTACHMENT_MISSING")

        content = parse_document(file_path)
        start = min(len(content), max(0, start_char))
        end = min(len(content), start + max(200, min(max_chars, 8000)))
        snippet = content[start:end]
        return (
            f"文件 `{safe_name}`（总字符数 {len(content)}，当前展示 [{start}:{end}]）：\n\n"
            f"{snippet}"
        )


file_service = FileService()
