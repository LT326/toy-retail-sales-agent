"""向量库抽象：Milvus（生产/联调）与内存实现（CI/单测）。

为什么留一个内存实现：
    CI 里拉 Milvus 三个容器要几分钟、占 2GB 内存，而检索逻辑本身
    （余弦相似度 top-k）与向量库无关。抽象成同一接口后，测试用内存实现，
    生产用 Milvus，代码路径完全一致。
"""

import logging
import math
from typing import Protocol

from app.config import settings

logger = logging.getLogger(__name__)


class VectorStore(Protocol):
    """向量库接口。"""

    def upsert(self, records: list[dict]) -> None:
        """写入/更新向量。records: [{"id", "vector", "chunk_id", "doc_title", "content"}]"""
        ...

    def search(self, vector: list[float], top_k: int = 3) -> list[dict]:
        """按向量检索，返回 [{"id", "chunk_id", "doc_title", "content", "score"}]。"""
        ...

    def delete_ids(self, ids: list[int]) -> None:
        """按主键删除向量（重新灌同一文档时用）。"""
        ...

    def delete_all(self) -> None:
        """清空集合（重新灌库时用）。"""
        ...


def _cosine(a: list[float], b: list[float]) -> float:
    """余弦相似度（分母加极小值防零向量）。"""
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb + 1e-12)


class InMemoryVectorStore:
    """内存向量库：余弦相似度检索，进程内保存。"""

    def __init__(self) -> None:
        self._data: dict[int, dict] = {}

    def upsert(self, records: list[dict]) -> None:
        for record in records:
            self._data[int(record["id"])] = record

    def search(self, vector: list[float], top_k: int = 3) -> list[dict]:
        scored = [
            {
                "id": rec["id"],
                "chunk_id": rec.get("chunk_id"),
                "doc_title": rec.get("doc_title", ""),
                "content": rec.get("content", ""),
                "score": _cosine(vector, rec["vector"]),
            }
            for rec in self._data.values()
        ]
        scored.sort(key=lambda item: -item["score"])
        return scored[:top_k]

    def delete_ids(self, ids: list[int]) -> None:
        for item in ids:
            self._data.pop(int(item), None)

    def delete_all(self) -> None:
        self._data.clear()


class MilvusVectorStore:
    """Milvus standalone 向量库（pymilvus MilvusClient）。"""

    def __init__(self, uri: str | None = None, collection: str | None = None) -> None:
        from pymilvus import MilvusClient

        self.collection = collection or settings.milvus_collection
        self.client = MilvusClient(uri=uri or settings.milvus_uri)
        self._ensure_collection()

    def _ensure_collection(self) -> None:
        """集合不存在时按固定 schema 建好并加载。"""
        from pymilvus import CollectionSchema, DataType, FieldSchema

        if self.client.has_collection(self.collection):
            self.client.load_collection(self.collection)
            return
        schema = CollectionSchema(
            fields=[
                FieldSchema(name="id", dtype=DataType.INT64, is_primary=True, auto_id=False),
                FieldSchema(
                    name="vector",
                    dtype=DataType.FLOAT_VECTOR,
                    dim=settings.embedding_dim,
                ),
                FieldSchema(name="chunk_id", dtype=DataType.INT64),
                FieldSchema(name="doc_title", dtype=DataType.VARCHAR, max_length=256),
                FieldSchema(name="content", dtype=DataType.VARCHAR, max_length=8192),
            ],
            description="星橙玩具门店知识库",
        )
        index_params = self.client.prepare_index_params()
        index_params.add_index(
            field_name="vector", index_type="AUTOINDEX", metric_type="COSINE"
        )
        self.client.create_collection(
            self.collection, schema=schema, index_params=index_params
        )
        self.client.load_collection(self.collection)
        logger.info("已创建并加载 Milvus 集合：%s", self.collection)

    def upsert(self, records: list[dict]) -> None:
        if not records:
            return
        self.client.upsert(self.collection, data=records)

    def search(self, vector: list[float], top_k: int = 3) -> list[dict]:
        results = self.client.search(
            self.collection,
            data=[vector],
            limit=top_k,
            output_fields=["chunk_id", "doc_title", "content"],
        )
        hits: list[dict] = []
        for group in results or []:
            for item in group:
                entity = item.get("entity", item)
                hits.append(
                    {
                        "id": item.get("id"),
                        "chunk_id": entity.get("chunk_id"),
                        "doc_title": entity.get("doc_title", ""),
                        "content": entity.get("content", ""),
                        "score": float(item.get("distance", 0.0)),
                    }
                )
        return hits

    def delete_ids(self, ids: list[int]) -> None:
        if not ids:
            return
        self.client.delete(self.collection, ids=[int(item) for item in ids])

    def delete_all(self) -> None:
        if self.client.has_collection(self.collection):
            self.client.drop_collection(self.collection)
        self._ensure_collection()


_store: VectorStore | None = None


def get_vector_store() -> VectorStore:
    """按配置取向量库单例（milvus / memory）。"""
    global _store
    if _store is None:
        if settings.vector_store == "milvus":
            try:
                _store = MilvusVectorStore()
            except Exception as exc:
                # 向量库不可用时降级为内存实现，保证服务能起来（健康检查会报告降级）
                logger.warning("Milvus 不可用，降级为内存向量库：%s", exc)
                _store = InMemoryVectorStore()
        else:
            _store = InMemoryVectorStore()
    return _store


def set_vector_store(store: VectorStore | None) -> None:
    """测试用：注入/重置向量库。"""
    global _store
    _store = store
