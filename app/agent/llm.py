"""LLM 接入：统一走阿里云百炼 OpenAI 兼容端点（langchain-openai 封装）。

为什么用 ChatOpenAI 而不是裸 openai SDK：
    LangGraph 的消息体系（HumanMessage / AIMessage / ToolMessage）与
    stream_mode="messages" 的 token 流都建立在 LangChain 消息对象之上，
    用同一套对象能省掉一层手工转换。

成本护栏（需求 NFR-02）：temperature / max_tokens / max_retries 全部来自配置，
不允许在业务代码里临时放大。
"""

import logging

from langchain_core.messages import AIMessage, BaseMessage
from langchain_openai import ChatOpenAI

from app.config import settings

logger = logging.getLogger(__name__)

# 测试用：注入假的模型工厂，避免单测真的调 API
_llm_factory = None


def set_llm_factory(factory) -> None:
    """注入自定义模型工厂（测试用）；传 None 恢复真实客户端。"""
    global _llm_factory
    _llm_factory = factory


def build_llm(
    model: str | None = None,
    temperature: float | None = None,
    max_tokens: int | None = None,
) -> ChatOpenAI:
    """构造一个对话模型客户端。

    Args:
        model: 模型名，默认取配置（qwen-plus）。
        temperature: 采样温度，默认取配置（0.2，业务决策要稳定）。
        max_tokens: 单次输出上限，默认取配置（700）。

    Returns:
        ChatOpenAI: 客户端实例。
    """
    if _llm_factory is not None:
        return _llm_factory(model=model, temperature=temperature, max_tokens=max_tokens)
    return ChatOpenAI(  # type: ignore[call-arg]
        model=model or settings.chat_model,
        # 运行时接受明文 str；langchain 的类型标注要求 SecretStr，属标注与实现不一致
        api_key=settings.dashscope_api_key,  # type: ignore[arg-type]
        base_url=settings.dashscope_base_url,
        temperature=settings.agent_temperature if temperature is None else temperature,
        max_tokens=max_tokens or settings.agent_max_tokens,
        # 超时与重试刻意收紧：单轮端到端有 10 秒预算（NFR-01），
        # 一次调用最多 45s + 1 次重试，避免"卡住再重试"把整轮拖到几分钟
        timeout=45,
        max_retries=1,
        # 流式聚合时也能拿到 usage（成本核算必须用 API 返回值，禁止估算）
        stream_usage=True,
    )


def text_of(message) -> str:
    """取消息的文本内容。

    content 的类型是 `str | list[str | dict]`（多模态内容块时是列表），
    直接当字符串用会让 mypy 报错，这里统一收敛成 str。

    Args:
        message: 任意带 content 字段的消息对象。

    Returns:
        str: 文本内容；content 不是字符串时返回空串。
    """
    content = getattr(message, "content", "")
    return content if isinstance(content, str) else ""


def invoke_streaming(llm, messages: list[BaseMessage]) -> AIMessage:
    """用流式调用并聚合为一个完整 AIMessage。

    为什么不用 llm.invoke：
        invoke 不会触发 on_llm_new_token，LangGraph 的 stream_mode="messages"
        就拿不到 token 流，前端只能等整轮结束。stream 聚合后既保留 token 流，
        又能拿到完整的 tool_calls 与 usage_metadata。

    Args:
        llm: 已绑定工具（可选）的模型客户端。
        messages: 消息列表（含系统提示词）。

    Returns:
        AIMessage: 聚合后的完整回复（可能是 AIMessageChunk，兼容 AIMessage）。
    """
    chunks = []
    try:
        for chunk in llm.stream(messages):
            chunks.append(chunk)
    except Exception as exc:
        # 流式失败（个别网关不支持）时退回一次性调用，保证功能可用
        logger.warning("流式调用失败，退回一次性调用：%s", exc)
        return llm.invoke(messages)
    if not chunks:
        return llm.invoke(messages)
    merged = chunks[0]
    for chunk in chunks[1:]:
        merged = merged + chunk
    return merged


def usage_of(message: AIMessage) -> dict:
    """从模型回复里取 token 用量，统一成 {prompt_tokens, completion_tokens}。

    Args:
        message: 模型回复消息。

    Returns:
        dict: 用量；接口未返回时为 0。
    """
    meta = getattr(message, "usage_metadata", None) or {}
    return {
        "prompt_tokens": int(meta.get("input_tokens", 0) or 0),
        "completion_tokens": int(meta.get("output_tokens", 0) or 0),
    }


def merge_usage(base: dict | None, add: dict) -> dict:
    """累加用量（状态里存全量，节点返回覆盖值）。"""
    base = base or {}
    return {
        "llm_calls": int(base.get("llm_calls", 0)) + 1,
        "prompt_tokens": int(base.get("prompt_tokens", 0))
        + int(add.get("prompt_tokens", 0)),
        "completion_tokens": int(base.get("completion_tokens", 0))
        + int(add.get("completion_tokens", 0)),
    }


def estimate_cost(usage: dict) -> float:
    """按配置单价估算成本（元）。

    Args:
        usage: {"prompt_tokens", "completion_tokens"}。

    Returns:
        float: 估算成本（元）。
    """
    return round(
        (
            usage.get("prompt_tokens", 0) * settings.price_in_per_1k
            + usage.get("completion_tokens", 0) * settings.price_out_per_1k
        )
        / 1000.0,
        6,
    )
