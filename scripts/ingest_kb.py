"""把 kb/ 目录灌进知识库（PG 存文本，Milvus 存向量）。

用法：
    uv run python scripts/ingest_kb.py                 # 灌 kb/ 下所有 .md
    uv run python scripts/ingest_kb.py --dir some/dir  # 指定目录
内容没变的文档会跳过，不重复消耗 embedding 费用。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.rag.ingest import ingest_directory  # noqa: E402
from app.rag.store import get_vector_store  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    """解析参数并灌库。"""
    parser = argparse.ArgumentParser(description="灌入知识库")
    parser.add_argument("--dir", default=str(ROOT / "kb"), help="Markdown 目录")
    args = parser.parse_args()

    store = get_vector_store()
    print(f"[向量库] {type(store).__name__}")

    db = SessionLocal()
    try:
        results = ingest_directory(db, args.dir)
    finally:
        db.close()

    for item in results:
        if item.get("error"):
            print(f"[失败] {item['title']}: {item['error']}")
        elif item.get("skipped"):
            print(f"[跳过] {item['title']}（内容未变，{item['chunks']} 块）")
        else:
            print(f"[灌入] {item['title']}: {item['chunks']} 块")
    failed = [item for item in results if item.get("error")]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
