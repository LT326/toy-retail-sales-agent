"""知识库接口：文档管理、灌库与检索测试（迭代方向 1 的运维入口）。"""

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import KbChunk, KbDocument
from app.rag.ingest import ingest_directory, ingest_text
from app.rag.search import retrieve
from app.schemas import KbDocumentRequest, KbSearchRequest

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/kb", tags=["kb"])


@router.get("/documents")
def list_documents(db: Session = Depends(get_db)) -> dict:
    """知识库文档列表。"""
    rows = db.query(KbDocument).order_by(KbDocument.id.desc()).all()
    return {
        "count": len(rows),
        "documents": [
            {
                "id": row.id,
                "title": row.title,
                "source_path": row.source_path,
                "chunk_count": row.chunk_count,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ],
    }


@router.get("/documents/{doc_id}/chunks")
def document_chunks(doc_id: int, db: Session = Depends(get_db)) -> dict:
    """某文档的切块（检查切分效果用）。"""
    rows = (
        db.query(KbChunk)
        .filter(KbChunk.doc_id == doc_id)
        .order_by(KbChunk.chunk_index)
        .all()
    )
    return {
        "doc_id": doc_id,
        "count": len(rows),
        "chunks": [
            {
                "id": row.id,
                "chunk_index": row.chunk_index,
                "parent_title": row.parent_title,
                "content": row.content,
                "vector_id": row.vector_id,
            }
            for row in rows
        ],
    }


@router.post("/documents")
def create_document(req: KbDocumentRequest, db: Session = Depends(get_db)) -> dict:
    """新增（或更新）一篇知识库文档并立即灌库。"""
    try:
        return ingest_text(db, req.title, req.content)
    except Exception as exc:
        logger.warning("灌库失败：%s", exc, exc_info=True)
        raise HTTPException(status_code=500, detail=f"灌库失败：{exc}") from exc


@router.post("/ingest-directory")
def ingest_kb_directory(directory: str = "kb", db: Session = Depends(get_db)) -> dict:
    """把仓库里的 kb/ 目录重新灌一遍（内容没变的文档会跳过）。"""
    results = ingest_directory(db, directory)
    return {"count": len(results), "results": results}


@router.post("/search")
def search_kb(req: KbSearchRequest, db: Session = Depends(get_db)) -> dict:
    """在线检索测试。"""
    return retrieve(db, req.query, req.top_k)
