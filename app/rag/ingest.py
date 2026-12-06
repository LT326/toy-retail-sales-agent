"""灌库：Markdown 文档 -> 切块 -> 向量化 -> 写 PG 与 Milvus。

设计要点：
1. PG 是文本真相源（kb_documents / kb_chunks），Milvus 只存向量与冗余正文，
   因此向量库丢了可以重新灌；
2. 同一文档内容没变（checksum 相同）就跳过，避免重复消耗 embedding 费用；
3. 重新灌同一文档时先删旧向量，防止检索到过期片段。
"""

import hashlib
import logging
from pathlib import Path

from sqlalchemy.orm import Session

from app.models import KbChunk, KbDocument
from app.rag.chunking import split_markdown
from app.rag.embeddings import embed_texts
from app.rag.store import get_vector_store

logger = logging.getLogger(__name__)


def _checksum(content: str) -> str:
    """内容指纹（sha256 前 32 位足够做去重）。"""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()[:32]


def ingest_text(
    db: Session, title: str, content: str, source_path: str = ""
) -> dict:
    """把一份文档灌进知识库。

    Args:
        db: 数据库会话。
        title: 文档标题（唯一）。
        content: Markdown 正文。
        source_path: 来源路径（审计用）。

    Returns:
        dict: {"title", "chunks", "skipped"}。
    """
    checksum = _checksum(content)
    existing = db.query(KbDocument).filter(KbDocument.title == title).first()
    if existing and existing.checksum == checksum:
        return {"title": title, "chunks": existing.chunk_count, "skipped": True}

    chunks = split_markdown(content)
    if not chunks:
        return {"title": title, "chunks": 0, "skipped": False, "note": "文档为空"}

    # 先向量化：失败就不写库，避免出现"有文本没向量"的半成品
    vectors = embed_texts([chunk["content"] for chunk in chunks])

    store = get_vector_store()
    if existing:
        old_ids = [chunk.id for chunk in existing.chunks if chunk.vector_id]
        if old_ids:
            try:
                store.delete_ids(old_ids)
            except Exception as exc:
                logger.warning("删除旧向量失败（继续重建）：%s", exc)
        for chunk in list(existing.chunks):
            db.delete(chunk)
        db.flush()
        doc = existing
    else:
        doc = KbDocument(title=title, source_path=source_path)
        db.add(doc)
        db.flush()

    records: list[dict] = []
    for index, chunk in enumerate(chunks):
        row = KbChunk(
            doc_id=doc.id,
            chunk_index=index,
            parent_title=chunk["parent_title"],
            content=chunk["content"],
        )
        db.add(row)
        db.flush()  # 拿到自增 id 作为 Milvus 主键
        row.vector_id = row.id
        records.append(
            {
                "id": row.id,
                "vector": vectors[index],
                "chunk_id": row.id,
                "doc_title": title,
                "content": chunk["content"],
            }
        )

    store.upsert(records)
    doc.checksum = checksum
    doc.source_path = source_path
    doc.chunk_count = len(chunks)
    db.commit()
    logger.info("已灌入文档《%s》，共 %d 块", title, len(chunks))
    return {"title": title, "chunks": len(chunks), "skipped": False}


def ingest_file(db: Session, path: str | Path) -> dict:
    """灌入单个 Markdown 文件（标题取一级标题或文件名）。"""
    file_path = Path(path)
    content = file_path.read_text(encoding="utf-8")
    title = file_path.stem
    for line in content.splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
            break
    return ingest_text(db, title, content, source_path=str(file_path))


def ingest_directory(db: Session, directory: str | Path) -> list[dict]:
    """灌入目录下所有 .md 文件。"""
    results: list[dict] = []
    for file_path in sorted(Path(directory).glob("*.md")):
        try:
            results.append(ingest_file(db, file_path))
        except Exception as exc:
            logger.warning("灌入 %s 失败：%s", file_path, exc)
            results.append({"title": file_path.stem, "error": str(exc)})
    return results
