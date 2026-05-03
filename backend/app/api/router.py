from fastapi import APIRouter

from app.api.routes.assist import router as assist_router
from app.api.routes.contracts import router as contracts_router
from app.api.routes.db import router as db_router
from app.api.routes.knowledge import router as knowledge_router
from app.api.routes.maidx import router as maidx_router
from app.api.routes.realtime import router as realtime_router
from app.api.routes.settings import router as settings_router

api_router = APIRouter()
api_router.include_router(assist_router)
api_router.include_router(contracts_router)
api_router.include_router(db_router)
api_router.include_router(maidx_router)
api_router.include_router(knowledge_router)
api_router.include_router(realtime_router)
api_router.include_router(settings_router)
