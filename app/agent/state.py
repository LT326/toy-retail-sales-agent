"""LangGraph 状态定义。

约定：
1. messages 用 add_messages 归并器 —— 跨轮对话历史由检查点持久化；
2. 其余字段是"本轮"字段，由 prepare 节点每轮重置（没有归并器，返回即覆盖）；
3. LangGraph 会静默丢弃未在此声明的键，新增字段必须先在这里登记。
"""

from typing import Annotated, TypedDict

from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    """一次对话轮次在图里流转的全部状态。"""

    # ---- 对话历史（跨轮持久化）----
    messages: Annotated[list, add_messages]

    # ---- 会话标识 ----
    user_id: str
    session_id: str
    turn_id: str

    # ---- 本轮上下文（prepare 重置）----
    last_user_text: str
    prefs: dict
    intent: str

    # ---- 工具与闸门 ----
    tools_called: list[str]
    tool_records: list[dict]
    program_reply: str | None
    # 真实性纠偏后待补的加购：补调成功后由程序侧确定性话术收尾（省一次 LLM 调用）
    pending_add_reply: bool

    # ---- 工程控制 ----
    corrections: int
    needs_correction: bool
    steps: int
    usage: dict
    audit: dict | None
    answer: str | None
