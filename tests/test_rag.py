"""RAG 测试：切块、内存向量库、灌库与检索链路（不依赖 Milvus 与真实 embedding）。"""

from app.models import KbChunk, KbDocument
from app.rag.chunking import split_markdown
from app.rag.ingest import ingest_text
from app.rag.search import retrieve
from app.rag.store import InMemoryVectorStore

DOC = """# 退换货政策

## 退货条件

商品自购买之日起 7 日内，凭购物小票可申请退货。

## 换货条件

商品 15 日内出现质量问题可免费换货。
"""


def test_split_markdown_keeps_headings():
    chunks = split_markdown(DOC)
    assert chunks
    titles = [c["parent_title"] for c in chunks]
    assert any("退货条件" in t for t in titles)
    assert any("退换货政策" in t for t in titles)
    assert all(c["content"].strip() for c in chunks)


def test_split_markdown_splits_long_section():
    long_text = "# 标题\n\n" + ("这是一段很长的政策说明。" * 60)
    chunks = split_markdown(long_text, max_len=200, overlap=20)
    assert len(chunks) > 1
    # 块长受 max_len 约束（重叠部分算在下一块开头，不会让单块超限）
    assert all(len(c["content"]) <= 220 for c in chunks)


def test_inmemory_store_search():
    store = InMemoryVectorStore()
    store.upsert(
        [
            {"id": 1, "vector": [1.0, 0.0], "chunk_id": 1, "doc_title": "A", "content": "a"},
            {"id": 2, "vector": [0.0, 1.0], "chunk_id": 2, "doc_title": "B", "content": "b"},
        ]
    )
    hits = store.search([1.0, 0.0], top_k=1)
    assert hits[0]["id"] == 1
    assert hits[0]["score"] > 0.99

    store.delete_ids([1])
    assert len(store.search([1.0, 0.0], top_k=5)) == 1


def test_ingest_and_retrieve(db):
    result = ingest_text(db, "退换货政策", DOC)
    assert result["chunks"] >= 2
    assert result["skipped"] is False

    assert db.query(KbDocument).count() == 1
    chunks = db.query(KbChunk).all()
    assert all(chunk.vector_id == chunk.id for chunk in chunks)

    hits = retrieve(db, "退货条件", top_k=3)
    assert hits["count"] >= 1
    assert hits["hits"][0]["id"] == 1
    assert "退" in hits["hits"][0]["content"] or "换" in hits["hits"][0]["content"]


def test_ingest_skips_unchanged(db):
    ingest_text(db, "退换货政策", DOC)
    again = ingest_text(db, "退换货政策", DOC)
    assert again["skipped"] is True
    assert db.query(KbChunk).count() >= 2


def test_ingest_rebuilds_on_change(db):
    ingest_text(db, "退换货政策", DOC)
    before = db.query(KbChunk).count()
    changed = DOC + "\n## 新增条款\n\n新增内容：礼盒不支持退货。\n"
    result = ingest_text(db, "退换货政策", changed)
    assert result["skipped"] is False
    assert db.query(KbChunk).count() >= before


def test_retrieve_empty_query(db):
    assert retrieve(db, "", top_k=3)["hits"] == []
