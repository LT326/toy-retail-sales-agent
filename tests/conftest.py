"""pytest 共享夹具。

隔离策略：
1. 用 SQLite 内存库替换 PostgreSQL（领域层与图节点都走 session_scope，
   打补丁 SessionLocal 即可全局生效），测试不依赖外部容器；
2. 每个用例清空全部表并重新写入种子数据（13 商品 + 4 条促销规则）；
3. 向量库换成内存实现，embedding 换成固定向量，测试零网络、零费用。
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.database as database_module
from app.database import Base
from app.models import (
    Cart,
    CartItem,
    ChatMessage,
    ChatSession,
    EvalRun,
    KbChunk,
    KbDocument,
    Order,
    OrderItem,
    Product,
    PromotionRule,
    TraceEvent,
    UserPreference,
)
from app.rag.store import InMemoryVectorStore, set_vector_store
from scripts.seed import PRODUCTS, RULES

ALL_MODELS = (
    CartItem,
    Cart,
    OrderItem,
    Order,
    UserPreference,
    ChatMessage,
    ChatSession,
    TraceEvent,
    KbChunk,
    KbDocument,
    EvalRun,
    Product,
    PromotionRule,
)


@pytest.fixture(scope="session")
def engine():
    """会话级 SQLite 内存引擎。"""
    eng = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(eng)
    yield eng
    eng.dispose()


@pytest.fixture()
def session_factory(engine, monkeypatch):
    """每个用例一个干净的库：清表 + 种子数据，并把 SessionLocal 指向它。"""
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    monkeypatch.setattr(database_module, "SessionLocal", factory)

    with factory() as db:
        for model in ALL_MODELS:
            db.query(model).delete()
        for pid, name, cat, amin, amax, price, stock, kw, desc in PRODUCTS:
            db.add(
                Product(
                    id=pid,
                    name=name,
                    category=cat,
                    age_min=amin,
                    age_max=amax,
                    price=price,
                    stock=stock,
                    keywords=kw,
                    description=desc,
                )
            )
        for code, value, desc in RULES:
            db.add(PromotionRule(code=code, value=value, description=desc, active=True))
        db.commit()

    yield factory


@pytest.fixture()
def db(session_factory):
    """给领域层单测用的会话。"""
    session = session_factory()
    try:
        yield session
    finally:
        session.rollback()
        session.close()


@pytest.fixture(autouse=True)
def memory_vector_store(monkeypatch):
    """向量库换成内存实现，embedding 换成确定性伪向量。"""
    store = InMemoryVectorStore()
    set_vector_store(store)

    def fake_embed_texts(texts: list[str]) -> list[list[float]]:
        # 用字符码构造 8 维伪向量：内容相同的文本向量相同，足够验证检索链路
        vectors = []
        for text in texts:
            vec = [0.0] * 8
            for index, char in enumerate(text or ""):
                vec[index % 8] += (ord(char) % 17) / 17.0
            vectors.append(vec)
        return vectors

    def fake_embed_query(text: str) -> list[float]:
        return fake_embed_texts([text])[0]

    import app.rag.embeddings as embeddings_module
    import app.rag.ingest as ingest_module
    import app.rag.search as search_module

    monkeypatch.setattr(embeddings_module, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(embeddings_module, "embed_query", fake_embed_query)
    monkeypatch.setattr(ingest_module, "embed_texts", fake_embed_texts)
    monkeypatch.setattr(search_module, "embed_query", fake_embed_query)

    yield store
    set_vector_store(None)


@pytest.fixture(autouse=True)
def offline_agent_settings(monkeypatch):
    """关掉两处可选的 LLM 调用（路由兜底、记忆 LLM 抽取），让单测完全脚本化。"""
    from app.config import settings

    monkeypatch.setattr(settings, "router_llm_fallback", False)
    monkeypatch.setattr(settings, "memory_llm_extract", False)
