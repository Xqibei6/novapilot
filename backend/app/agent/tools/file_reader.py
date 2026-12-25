from __future__ import annotations

from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, Field

from app.agent.context import AgentRunContext
from app.core.exceptions import AppError
from app.schemas.chat import SourceItem
from app.db.database import SessionLocal
from app.services.file_service import file_service


class ReadFileInput(BaseModel):
    filename: str = Field(..., description="当前会话已上传附件的文件名")
    start_char: int = Field(default=0, ge=0, description="起始字符偏移量")
    max_chars: int = Field(default=4000, ge=200, le=8000, description="本次最多读取的字符数")


def make_file_reader_tool(ctx: AgentRunContext) -> StructuredTool:
    def _read_file(filename: str, start_char: int = 0, max_chars: int = 4000) -> str:
        db = SessionLocal()
        try:
            result = file_service.read_attachment_slice(
                db,
                conversation_id=ctx.conversation_id,
                filename=filename,
                start_char=start_char,
                max_chars=max_chars,
            )
            ctx.add_source(SourceItem(source_type="file", title=filename, snippet=result[:220]))
            return result
        except AppError as exc:
            raise ToolException(exc.message) from exc
        finally:
            db.close()

    return StructuredTool.from_function(
        func=_read_file,
        name="read_session_file",
        description="分段读取当前会话中用户上传的大文件内容。当系统提示中仅提供文件预览时，可调用此工具读取指定字符区间。",
        args_schema=ReadFileInput,
    )
