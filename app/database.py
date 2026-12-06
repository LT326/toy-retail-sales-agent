"""数据库引擎与会话。

设计要点：
1. 同步 SQLAlchemy 2.x + psycopg3：Agent 节点与工具全部跑在同步栈上，
   配合 FastAPI 的线程池执行，避免在工具里混用 async 造成的隐式坑；
2. 领域层函数一律接收 db 参数，不自己开连接 —— 事务边界由调用方控制
   （下单这类"扣库存 + 计价 + 写订单"必须在一个事务里）。
"""

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


engine = create_engine(settings.database_url, pool_pre_ping=True, future=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：每个请求一个会话，结束后关闭。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Generator[Session, None, None]:
    """脚本与 Agent 节点用的事务上下文：正常提交，异常回滚。"""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
