"""Local, disposable demo with 100 synthetic documents. Run from backend."""
import asyncio
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from benchmarks.dataset import load_data, vectors_for


async def seed():
    from app.db.database import SessionLocal, init_db
    from app.services.kb_service import kb_service
    init_db()
    docs, cases = load_data()
    vectors, _ = await vectors_for(docs, cases, online=False)
    by_text = dict(zip(docs.values(), vectors, strict=True))

    async def embed(texts):
        assert len(texts) == 1
        return by_text[texts[0]][None, :]

    with SessionLocal() as db:
        kb = kb_service.create_kb(db, "示例条款", "评测演示专用，全部为虚构资料。关闭演示服务后数据清除，请勿上传私人资料。")
        for key, text in docs.items():
            await kb_service.add_document(db, kb.id, f"{key}.txt", text.encode(), embed_fn=embed)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="nova-retrieval-demo-") as tmp:
        os.environ["STORAGE_DIR"] = tmp
        from app.core.config import get_settings
        from app.db.database import engine
        if get_settings().storage_root.resolve() != Path(tmp).resolve():
            raise RuntimeError("Expected a fresh demo directory")
        try:
            asyncio.run(seed())
            uvicorn.run("app.main:app", host="127.0.0.1", port=8010)
        finally:
            engine.dispose()
