"""向量化：统一走百炼 text-embedding-v3（1024 维）。

复用第 8 章的工程经验：
1. 批量调用（百炼单次条数有限），由 OpenAIEmbeddings 的 chunk_size 控制；
2. 维度从配置读取，换模型时不用改代码；
3. 进程内缓存客户端，避免每次调用重建连接。
"""

from functools import lru_cache

from langchain_openai import OpenAIEmbeddings

from app.config import settings

# 百炼 embedding 接口单次最多接受的文本条数
EMBED_BATCH = 10


@lru_cache(maxsize=1)
def get_embeddings() -> OpenAIEmbeddings:
    """取单例 embedding 客户端。

    check_embedding_ctx_length=False 是必须的：langchain 默认会用 tiktoken
    把文本切成 token id 数组再发（OpenAI 官方接口接受），而百炼的
    text-embedding-v3 只接受字符串，实测会报
    "contents is neither str nor list of str"。关掉后直接发原文。
    """
    return OpenAIEmbeddings(
        model=settings.embedding_model,
        # 运行时接受明文 str；langchain 的类型标注要求 SecretStr
        api_key=settings.dashscope_api_key,  # type: ignore[arg-type]
        base_url=settings.dashscope_base_url,
        dimensions=settings.embedding_dim,
        chunk_size=EMBED_BATCH,
        check_embedding_ctx_length=False,
    )


def embed_texts(texts: list[str]) -> list[list[float]]:
    """把一批文本转成向量（顺序与输入一致）。

    Args:
        texts: 文本列表。

    Returns:
        list[list[float]]: 向量列表。
    """
    if not texts:
        return []
    return get_embeddings().embed_documents(texts)


def embed_query(text: str) -> list[float]:
    """把单个查询转成向量。"""
    return get_embeddings().embed_query(text)
