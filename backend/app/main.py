import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from app.config import settings


def _cors_origins() -> list[str]:
    local_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:3000",
        "http://127.0.0.1:3000",
    ]
    return sorted(set(settings.CORS_ORIGINS + local_origins))


@asynccontextmanager
async def lifespan(app: FastAPI):
    os.makedirs("outputs", exist_ok=True)
    logger.info("CompeteX-Agent starting up")
    logger.info(f"CORS origins: {_cors_origins()}")
    from app.db.session import init_db
    init_db()
    yield
    logger.info("CompeteX-Agent shutting down")


app = FastAPI(
    title="CompeteX-Agent",
    description="AI 驱动的竞品分析 Agent 协作系统",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_origin_regex=r"^http://(localhost|127\.0\.0\.1):\d+$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.routers import projects, tasks
app.include_router(projects.router)
app.include_router(tasks.router)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": "0.1.0"}
