from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.router import api_router
from app.core.logging import configure_logging
from app.core.settings import settings
from app.models.base import ResponseEnvelope
from app.state.runtime import AppRuntimeState

configure_logging()

app = FastAPI(title=settings.app_name)
app.state.runtime = AppRuntimeState()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(api_router)


@app.get("/healthz")
async def healthcheck() -> ResponseEnvelope[dict]:
    return ResponseEnvelope.success(
        request_id="healthz",
        data={
            "status": "healthy",
            "env": settings.app_env,
        },
    )
