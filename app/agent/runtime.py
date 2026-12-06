"""运行时：编译带检查点的图，并提供"跑一轮"的同步与流式入口。

为什么同步：SQLAlchemy 会话、psycopg 检查点、LangGraph 图全部用同步栈，
FastAPI 把 def 端点与同步生成器放进线程池执行，避免 async/await 混用。

事件协议（SSE 用）：
    {"type": "route", "intent": ...}      路由结果
    {"type": "node", "node": ...}         节点开始/结束
    {"type": "token", "content": ...}     LLM token 流
    {"type": "tool", "name", "args", "result"}   工具调用
    {"type": "gate", "gate": ...}         确认闸门事件
    {"type": "correction", "message": ...}  真实性纠偏
    {"type": "audit", "passed", "violations"}  计价审计
    {"type": "answer", "answer": ...}     最终回答
    {"type": "done", "answer", "usage", "cost", ...}  轮次结束汇总
"""

import logging
import uuid
from collections.abc import Generator

from langchain_core.messages import AIMessageChunk, HumanMessage

from app.agent.graph import LLM_NODES, build_graph
from app.agent.llm import estimate_cost
from app.config import settings

logger = logging.getLogger(__name__)

_graph = None
_checkpointer_cm = None


def get_graph():
    """取单例图（首次调用时建立 Postgres 检查点并建表）。"""
    global _graph, _checkpointer_cm
    if _graph is None:
        from langgraph.checkpoint.postgres import PostgresSaver

        _checkpointer_cm = PostgresSaver.from_conn_string(
            settings.checkpoint_database_url
        )
        saver = _checkpointer_cm.__enter__()
        saver.setup()
        _graph = build_graph(checkpointer=saver)
    return _graph


def set_graph(graph) -> None:
    """测试用：注入自定义图（避免连库）。"""
    global _graph
    _graph = graph


def _inputs(user_id: str, session_id: str, text: str) -> dict:
    """构造一次 invoke 的输入状态。"""
    return {
        "messages": [HumanMessage(content=text)],
        "user_id": user_id,
        "session_id": session_id,
        "turn_id": uuid.uuid4().hex,
    }


def stream_turn(
    user_id: str, session_id: str, text: str
) -> Generator[dict, None, None]:
    """跑一轮对话，逐事件产出（供 SSE 接口直接转成 data: 行）。

    Args:
        user_id: 顾客标识。
        session_id: 会话标识（同时是 LangGraph thread_id）。
        text: 顾客消息原文。

    Yields:
        dict: 事件。
    """
    graph = get_graph()
    sink: list[dict] = []
    config = {
        "configurable": {"thread_id": session_id, "emit": sink.append},
        "recursion_limit": 40,
    }

    try:
        for mode, payload in graph.stream(
            _inputs(user_id, session_id, text),
            config=config,
            stream_mode=["updates", "messages"],
        ):
            while sink:
                yield sink.pop(0)
            if mode == "messages":
                message, meta = payload
                node = (meta or {}).get("langgraph_node")
                if (
                    isinstance(message, AIMessageChunk)
                    and message.content
                    and node in LLM_NODES
                ):
                    yield {"type": "token", "content": message.content}
            elif mode == "updates":
                for node in payload:
                    yield {"type": "node", "node": node}
        while sink:
            yield sink.pop(0)
    except Exception as exc:  # 图执行异常也要给前端一个明确事件
        logger.exception("对话轮次执行失败")
        yield {"type": "error", "message": f"处理失败：{exc}"}
        return

    state = graph.get_state(config).values or {}
    usage = state.get("usage") or {}
    yield {
        "type": "done",
        "answer": state.get("answer", ""),
        "intent": state.get("intent", ""),
        "tools": state.get("tools_called") or [],
        "audit": state.get("audit"),
        "usage": usage,
        "cost": estimate_cost(usage),
    }


def run_turn(user_id: str, session_id: str, text: str) -> dict:
    """跑一轮对话并返回汇总（非流式接口与评估脚本用）。

    Args:
        user_id: 顾客标识。
        session_id: 会话标识。
        text: 顾客消息原文。

    Returns:
        dict: {"answer", "intent", "tools", "audit", "usage", "cost", "events"}。
    """
    events: list[dict] = []
    done: dict = {}
    for event in stream_turn(user_id, session_id, text):
        if event.get("type") == "token":
            continue  # 非流式场景不需要 token 明细
        events.append(event)
        if event.get("type") in ("done", "error"):
            done = event
    return {
        "answer": done.get("answer", ""),
        "intent": done.get("intent", ""),
        "tools": done.get("tools", []),
        "audit": done.get("audit"),
        "usage": done.get("usage", {}),
        "cost": done.get("cost", 0.0),
        "events": events,
        "error": done.get("message", ""),
    }
