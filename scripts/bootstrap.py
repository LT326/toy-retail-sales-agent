"""容器启动入口：迁移 -> 种子数据 -> 灌知识库 -> 启动 uvicorn。

为什么把迁移和灌库放在启动前：
    docker compose up 之后不需要人再手动敲三条命令，
    "一条命令起全栈"是演示与 CI 冒烟的前提。

用法：
    uv run python scripts/bootstrap.py            # 迁移+种子+灌库+启动
    uv run python scripts/bootstrap.py --no-serve # 只做初始化，不启动服务
"""

import argparse
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import uvicorn  # noqa: E402
from alembic.config import Config  # noqa: E402

from alembic import command  # noqa: E402
from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.rag.ingest import ingest_directory  # noqa: E402
from scripts.seed import seed  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(levelname)s [%(name)s] %(message)s")
logger = logging.getLogger("bootstrap")

ROOT = Path(__file__).resolve().parent.parent


def run_migrations() -> None:
    """把数据库迁移到最新版本。"""
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "alembic"))
    command.upgrade(config, "head")
    logger.info("数据库迁移完成")


def ingest_kb() -> None:
    """灌入 kb/ 目录（向量库不可用时只告警，不阻断启动）。"""
    try:
        db = SessionLocal()
        try:
            results = ingest_directory(db, ROOT / "kb")
            logger.info("知识库灌入结果：%s", results)
        finally:
            db.close()
    except Exception as exc:
        logger.warning("知识库灌入失败（不影响主流程）：%s", exc)


def main() -> None:
    """初始化并（可选）启动服务。"""
    parser = argparse.ArgumentParser(description="初始化并启动服务")
    parser.add_argument("--no-serve", action="store_true", help="只初始化不启动")
    parser.add_argument("--skip-kb", action="store_true", help="跳过知识库灌入")
    args = parser.parse_args()

    run_migrations()
    seed()
    if not args.skip_kb:
        ingest_kb()

    if args.no_serve:
        logger.info("初始化完成（未启动服务）")
        return
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        log_level="info",
    )


if __name__ == "__main__":
    main()
