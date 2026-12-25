from fastapi import APIRouter

from app.api import chat, kb, sessions, system

api_router = APIRouter(prefix="/api/v1")
api_router.include_router(system.router)
api_router.include_router(sessions.router)
api_router.include_router(kb.router)
api_router.include_router(chat.router)
