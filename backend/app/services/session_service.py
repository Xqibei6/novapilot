from __future__ import annotations

import json
import shutil
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.db.models import Conversation, Message, SessionAttachment, utc_now
from app.schemas.chat import ArtifactItem, MessageOut, SourceItem, ToolTraceItem
from app.schemas.session import AttachmentOut, SessionDetailOut, SessionSummaryOut

DEFAULT_SYSTEM_PROMPT = (
    "你是 NovaPilot，一名专业、严谨、善于使用工具和本地知识库解决问题的私人 AI 助理。"
    "请优先依据工具返回和知识库内容作答，必要时主动引用资料来源，默认使用清晰规范的中文回复。"
)


def _deserialize_message(msg: Message) -> MessageOut:
    return MessageOut(
        id=msg.id,
        role=msg.role,
        content=msg.content,
        tool_traces=[ToolTraceItem(**t) for t in json.loads(msg.tool_traces_json or "[]")],
        artifacts=[ArtifactItem(**a) for a in json.loads(msg.artifacts_json or "[]")],
        sources=[SourceItem(**s) for s in json.loads(msg.sources_json or "[]")],
        created_at=msg.created_at,
    )


class SessionService:
    def create_session(
        self,
        db: Session,
        title: str = "新对话",
        system_prompt: str | None = None,
    ) -> Conversation:
        conv = Conversation(
            title=title.strip() or "新对话",
            system_prompt=(system_prompt or DEFAULT_SYSTEM_PROMPT).strip(),
        )
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv

    def get_session(self, db: Session, session_id: str) -> Conversation:
        conv = db.get(Conversation, session_id)
        if not conv:
            raise AppError("会话不存在", status_code=404, code="SESSION_NOT_FOUND")
        return conv

    def get_or_create_session(
        self,
        db: Session,
        session_id: str | None,
        system_prompt: str | None = None,
    ) -> Conversation:
        if session_id:
            return self.get_session(db, session_id)
        return self.create_session(db, system_prompt=system_prompt)

    def list_sessions(self, db: Session) -> list[SessionSummaryOut]:
        messages = select(func.count(Message.id)).where(Message.conversation_id == Conversation.id).scalar_subquery()
        attachments = select(func.count(SessionAttachment.id)).where(
            SessionAttachment.conversation_id == Conversation.id
        ).scalar_subquery()
        convs = db.execute(select(Conversation, messages, attachments).order_by(Conversation.updated_at.desc()))
        return [
            SessionSummaryOut(
                id=c.id,
                title=c.title,
                message_count=message_count,
                attachment_count=attachment_count,
                created_at=c.created_at,
                updated_at=c.updated_at,
            )
            for c, message_count, attachment_count in convs
        ]

    def get_session_detail(self, db: Session, session_id: str) -> SessionDetailOut:
        conv = self.get_session(db, session_id)
        return SessionDetailOut(
            id=conv.id,
            title=conv.title,
            system_prompt=conv.system_prompt,
            messages=[_deserialize_message(m) for m in conv.messages],
            attachments=[
                AttachmentOut(
                    id=a.id,
                    filename=a.filename,
                    file_size=a.file_size,
                    char_count=a.char_count,
                    file_type=a.file_type,
                    preview_text=a.preview_text,
                    created_at=a.created_at,
                )
                for a in conv.attachments
            ],
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )

    def rename_session(self, db: Session, session_id: str, title: str) -> SessionSummaryOut:
        conv = self.get_session(db, session_id)
        conv.title = title.strip()
        conv.updated_at = utc_now()
        db.commit()
        db.refresh(conv)
        return SessionSummaryOut(
            id=conv.id,
            title=conv.title,
            message_count=len(conv.messages),
            attachment_count=len(conv.attachments),
            created_at=conv.created_at,
            updated_at=conv.updated_at,
        )

    def delete_session(self, db: Session, session_id: str) -> None:
        conv = self.get_session(db, session_id)
        settings = get_settings()
        session_dir = settings.sessions_dir / conv.id
        media_dir = settings.media_dir / conv.id
        if session_dir.exists():
            shutil.rmtree(session_dir, ignore_errors=True)
        if media_dir.exists():
            shutil.rmtree(media_dir, ignore_errors=True)
        db.delete(conv)
        db.commit()

    def add_message(
        self,
        db: Session,
        conversation: Conversation,
        role: str,
        content: str,
        tool_traces: list[ToolTraceItem] | None = None,
        artifacts: list[ArtifactItem] | None = None,
        sources: list[SourceItem] | None = None,
    ) -> Message:
        msg = Message(
            conversation_id=conversation.id,
            role=role,
            content=content,
            tool_traces_json=json.dumps([t.model_dump() for t in (tool_traces or [])], ensure_ascii=False),
            artifacts_json=json.dumps([a.model_dump() for a in (artifacts or [])], ensure_ascii=False),
            sources_json=json.dumps([s.model_dump() for s in (sources or [])], ensure_ascii=False),
        )
        # Auto-generate title from the first user prompt
        if role == "user" and conversation.title == "新对话" and len(conversation.messages) == 0:
            compact = " ".join(content.strip().split())
            conversation.title = compact[:24] + ("…" if len(compact) > 24 else "")
        conversation.updated_at = utc_now()
        db.add(msg)
        db.commit()
        db.refresh(msg)
        return msg

    def get_recent_history(self, db: Session, session_id: str, max_turns: int = 8) -> list[dict[str, str]]:
        if max_turns <= 0:
            return []
        # Preserve the visible user message after a failed/cancelled stream, but
        # never feed an unanswered question back to the model on the next turn.
        rows = db.execute(
            select(Message.role, Message.content)
            .where(Message.conversation_id == session_id)
            .order_by(Message.created_at.desc())
            .execution_options(yield_per=64)
        )
        history = []
        answer = None
        try:
            for role, content in rows:
                if role == "assistant":
                    answer = content
                elif role == "user" and answer:
                    history.extend([{"role": "assistant", "content": answer}, {"role": "user", "content": content}])
                    answer = None
                    if len(history) >= max_turns * 2:
                        break
        finally:
            rows.close()
        return history[::-1]


session_service = SessionService()
