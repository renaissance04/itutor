from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import (
    routes_auth,
    routes_documents,
    routes_courses,
    routes_health,
    routes_learning,
    routes_rag,
    routes_retrieval,
    routes_sessions,
)
from app.core.config import settings
from app.core.database import Base, engine
from app.core.errors import register_error_handlers
from app.core.logging import setup_logging

setup_logging()
logger = logging.getLogger(__name__)

description = """
ITutor 2.0 — 基于互动交流的智能教学与学习过程评价系统。

- 苏格拉底式 AI 教学（LangGraph 工作流）
- 五维能力评价与可解释掌握度算法
- 学习证据追踪与学习报告
"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    # SQLite dev convenience: ensure tables exist. Use Alembic in production.
    if settings.is_sqlite:
        import app.models  # noqa: F401  ensure models are registered

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    logger.info("ITutor started in %s mode", settings.app_env)
    yield
    await engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="ITutor API",
        version="2.0.0",
        description=description,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_error_handlers(app)

    app.include_router(routes_health.router, prefix="/api")
    app.include_router(routes_auth.router, prefix="/api")
    app.include_router(routes_courses.router, prefix="/api")
    app.include_router(routes_sessions.router, prefix="/api")
    app.include_router(routes_learning.router, prefix="/api")
    app.include_router(routes_documents.router, prefix="/api")
    app.include_router(routes_retrieval.router, prefix="/api")
    app.include_router(routes_rag.router, prefix="/api")

    @app.get("/")
    async def root():
        return {"name": "ITutor API", "version": "2.0.0", "docs": "/docs"}

    return app


app = create_app()
