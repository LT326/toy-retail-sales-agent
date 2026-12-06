"""检索：把问题向量化后到向量库取 top-k 片段。

返回的 hits 带从 1 开始的编号，知识问答 Agent 用它做 [编号] 引用标注。
"""

import logging

from sqlalchemy.orm import Session

from app.rag.embeddings import embed_query
from app.rag.store import get_vector_store

logger = logging.getLogger(__name__)


def retrieve(db: Session, query: str, top_k: int = 3) -> dict:
    """检索知识库片段。

    Args:
        db: 数据库会话（预留：需要时回查 PG 补全元数据）。
        query: 检索问题。
        top_k: 返回片段数。

    Returns:
        dict: {"query", "count", "hits": [{"id", "doc_title", "content", "score"}]}；
              失败时返回 {"error": ...}。
    """
    if not query or not query.strip():
        return {"query": query, "count": 0, "hits": []}
    try:
        vector = embed_query(query)
        raw_hits = get_vector_store().search(vector, top_k=max(1, int(top_k)))
    except Exception as exc:
        logger.warning("知识库检索失败：%s", exc)
        return {"error": f"知识库检索失败：{exc}", "hits": []}

    hits = [
        {
            "id": index + 1,
            "doc_title": hit.get("doc_title", ""),
            "content": hit.get("content", ""),
            "score": round(float(hit.get("score", 0.0)), 4),
        }
        for index, hit in enumerate(raw_hits)
    ]
    return {"query": query, "count": len(hits), "hits": hits}
