"""FastAPI 应用入口。

路由划分：
    /health              健康检查（数据库 + 向量库状态）
    /api/chat*           对话（SSE 流式 / 非流式）、会话与轨迹
    /api/products|cart|orders   商品、购物车、订单
    /api/kb*             知识库文档、灌库与检索
    /api/eval*           场景化评估
"""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app import database
from app.api import chat, kb, products
from app.api import eval as eval_api
from app.config import settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)

app = FastAPI(
    title="星橙玩具零售销售智能体",
    description="LangGraph 多 Agent + FastAPI + PostgreSQL + Milvus RAG + Vue3",
    version="0.1.0",
)

# CORS 只放配置里的白名单（开发端口），生产由 nginx 同源反代，不需要通配符
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()
    ],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(chat.router)
app.include_router(products.router)
app.include_router(kb.router)
app.include_router(eval_api.router)


@app.get("/health", tags=["system"])
def health() -> dict:
    """健康检查：数据库连通性 + 向量库实现 + 当前模型。"""
    db_ok = False
    db_error = ""
    try:
        db = database.SessionLocal()
        db.execute(text("select 1"))
        db.close()
        db_ok = True
    except Exception as exc:
        db_error = str(exc)

    vector_store = "unknown"
    try:
        from app.rag.store import get_vector_store

        vector_store = type(get_vector_store()).__name__
    except Exception as exc:
        vector_store = f"error: {exc}"

    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "database_error": db_error,
        "vector_store": vector_store,
        "chat_model": settings.chat_model,
        "embedding_model": settings.embedding_model,
    }
