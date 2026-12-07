"""LangGraph 多 Agent 图（迭代方向 2：路由 + 专职 Agent + 计价审计）。

拓扑：

    START -> prepare -> router ─┬─> shop_llm <-> shop_tools ─┐
                                │        └─> truthfulness ───┤
                                ├─> kb_llm  <-> kb_tools ────┤
                                ├─> chitchat ────────────────┤
                                └─> aftersales ──────────────┴─> price_audit -> finalize -> END

设计要点：
1. 决策权与执行权分离：模型只产出 tool_calls，执行在 shop_tools/kb_tools；
2. create_order 的放行由 gate.py 按顾客原话判定，话术由程序生成；
3. truthfulness 在模型给出最终回答后对账，不一致就回灌纠偏（每轮最多一次）；
4. price_audit 是"第二双眼睛"：回答里的金额必须来自本轮工具记录；
5. 高危动作（闸门）与转人工的对外话术都不经模型转述，省调用也防注入。
"""

import json
import logging
import re

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.graph import END, START, StateGraph

from app.agent import audit as audit_mod
from app.agent import memory, truthfulness
from app.agent.llm import (
    build_llm,
    invoke_streaming,
    merge_usage,
    text_of,
    usage_of,
)
from app.agent.prompts import (
    AFTERSALES_REPLY,
    AUDIT_PROMPT,
    CHITCHAT_PROMPT,
    FALLBACK_TIMEOUT,
    KB_PROMPT,
    ROUTER_PROMPT,
    build_shop_prompt,
)
from app.agent.state import AgentState
from app.agent.tools import (
    KB_TOOL_NAMES,
    TOOLS_SPEC,
    ToolContext,
    ToolOutcome,
    dispatch,
    outcome_to_json,
)
from app.config import settings
from app.database import session_scope
from app.domain.pricing import load_rules
from app.models import ChatMessage, ChatSession, TraceEvent

logger = logging.getLogger(__name__)

# 会产生 token 流的节点（前端据此决定是否把 chunk 当作打字机输出）
LLM_NODES = {"shop_llm", "kb_llm", "chitchat"}

# 单轮最多回灌纠偏两次（加购漏做 + 询价漏算可能同时出现）
MAX_CORRECTIONS = 2

# 纯拒绝句：不需要模型再组织语言，直接用确定性话术（省一次调用、也避免话术漂移）
REFUSE_SHORTCUT_RE = re.compile(r"先不下|不下单|暂不|取消下单|再想想|再看看")
REFUSE_REPLY = "好的，先不帮您下单，购物车我先留着，想好了随时跟我说确认下单就行。"

# ---------------------------------------------------------------------------
# 意图路由规则（规则优先，命中不了再考虑一次小调用）
# ---------------------------------------------------------------------------
RULE_KB = re.compile(
    r"活动细则|细则|政策|退换货|会员制度|积分|发票|规则|几折|满减规则|促销规则|有效期|几天|多久"
)
RULE_AFTERSALES = re.compile(r"投诉|退货|换货|退款|售后|付款|支付|店长|电话|工号|差评")
RULE_SHOPPING = re.compile(
    r"推荐|商品|玩具|价格|多少钱|库存|有货|加购|购物车|下单|买|预算|岁|喜欢|礼盒|套装|会员"
    r"|确认|先不下|不要了|再想想|再看看|清空|结算"
    r"|礼物|礼品|送人|生日|最火|热门|爆款|畅销|销量|卖得"
)
RULE_CHITCHAT = re.compile(r"天气|新闻|笑话|唱歌|你是谁|你叫什么|无聊|吃饭|股票")

INTENTS = ("shopping", "kb", "aftersales", "chitchat")


def rule_route(text: str) -> str | None:
    """规则路由：命中返回意图，未命中返回 None（交给 LLM 兜底）。

    顺序刻意是 kb -> aftersales -> shopping -> chitchat：
    "退换货政策"要先落到知识库，而"我要退货"才是转人工。
    """
    if not text:
        return "shopping"
    if RULE_KB.search(text):
        return "kb"
    if RULE_AFTERSALES.search(text):
        return "aftersales"
    if RULE_SHOPPING.search(text):
        return "shopping"
    if RULE_CHITCHAT.search(text):
        return "chitchat"
    return None


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _emit(config, event: dict) -> None:
    """把事件推给外部（流式接口用）；没有 sink 时静默丢弃。"""
    cfg = (config or {}).get("configurable") or {}
    sink = cfg.get("emit")
    if sink is not None:
        try:
            sink(event)
        except Exception:  # 事件推送失败不能影响主流程
            logger.warning("事件推送失败：%s", event, exc_info=True)


def _trace(db, state: AgentState, event_type: str, tool: str | None = None,
           args: dict | None = None, result: str = "", step: int = 0) -> None:
    """写一条轨迹事件（验收可回放、失败可审计）。"""
    db.add(
        TraceEvent(
            session_id=state.get("session_id", ""),
            turn_id=state.get("turn_id", ""),
            step=step,
            event_type=event_type,
            tool=tool,
            args=args,
            result=(result or "")[:2000],
        )
    )


def _ensure_session(db, state: AgentState) -> None:
    """会话不存在时补建（幂等）。"""
    session_id = state.get("session_id", "")
    if not session_id:
        return
    if db.query(ChatSession).filter(ChatSession.session_id == session_id).first():
        return
    db.add(
        ChatSession(
            session_id=session_id,
            user_id=state.get("user_id", "anonymous"),
            title=(state.get("last_user_text", "") or "新会话")[:60],
        )
    )


def _last_ai_content(state: AgentState) -> str:
    """取最近一条 AI 消息的文本内容。"""
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, AIMessage):
            return text_of(msg).strip()
    return ""


def _tool_calls_of(message) -> list[dict]:
    """兼容 AIMessage / AIMessageChunk 的 tool_calls 字段。"""
    calls = getattr(message, "tool_calls", None) or []
    out: list[dict] = []
    for call in calls:
        if isinstance(call, dict):
            out.append(
                {
                    "name": call.get("name", ""),
                    "args": call.get("args") or {},
                    "id": call.get("id", ""),
                }
            )
        else:  # 兜底：对象形态
            out.append(
                {
                    "name": getattr(call, "name", ""),
                    "args": getattr(call, "args", {}) or {},
                    "id": getattr(call, "id", ""),
                }
            )
    return out


def _deterministic_price_reply(tool_records: list[dict]) -> str:
    """价格审计无法修复时的确定性兜底话术（金额只取工具返回的 final_total）。"""
    for record in reversed(tool_records):
        result = record.get("result")
        if isinstance(result, dict):
            if isinstance(result.get("final_total"), (int, float)):
                return f"以计价工具结果为准，应付 {result['final_total']} 元。"
            order = result.get("order")
            if isinstance(order, dict):
                amounts = order.get("amounts") or {}
                if isinstance(amounts.get("final_total"), (int, float)):
                    return f"以计价工具结果为准，应付 {amounts['final_total']} 元。"
    return "价格请以计价工具的结果为准，我这边不能口算，请稍等。"


# ---------------------------------------------------------------------------
# 节点
# ---------------------------------------------------------------------------
def prepare(state: AgentState, config=None) -> dict:
    """本轮入口：重置本轮字段 + 抽取长期记忆 + 注入偏好。"""
    last_user = ""
    for msg in reversed(state.get("messages") or []):
        if isinstance(msg, HumanMessage):
            last_user = text_of(msg)
            break

    prefs: dict = {}
    with session_scope() as db:
        prefs = memory.extract_and_save(db, state.get("user_id", "anonymous"), last_user)
        _ensure_session(db, state)

    return {
        "last_user_text": last_user,
        "prefs": prefs,
        "intent": "",
        "tools_called": [],
        "tool_records": [],
        "program_reply": None,
        "pending_add_reply": False,
        "corrections": 0,
        "needs_correction": False,
        "steps": 0,
        "usage": {},
        "audit": None,
        "answer": None,
    }


def router(state: AgentState, config=None) -> dict:
    """意图路由：规则优先，未命中时用一次小调用做分类。"""
    text = state.get("last_user_text", "")
    intent = rule_route(text)
    usage = state.get("usage") or {}

    if intent is None:
        if settings.router_llm_fallback:
            try:
                llm = build_llm(temperature=0.0, max_tokens=32)
                resp = llm.invoke(
                    [
                        SystemMessage(content=ROUTER_PROMPT),
                        HumanMessage(content=text),
                    ]
                )
                usage = merge_usage(usage, usage_of(resp))
                raw = text_of(resp).strip()
                raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
                parsed = json.loads(raw)
                candidate = parsed.get("intent")
                intent = candidate if candidate in INTENTS else "shopping"
            except Exception as exc:
                logger.warning("路由 LLM 兜底失败，回落 shopping：%s", exc)
                intent = "shopping"
        else:
            intent = "shopping"

    _emit(config, {"type": "route", "intent": intent})
    with session_scope() as db:
        _trace(db, state, "route", result=intent)
    return {"intent": intent, "usage": usage}


def shop_llm(state: AgentState, config=None) -> dict:
    """导购 Agent：绑定全部工具，由模型决定调哪个。"""
    llm = build_llm().bind_tools(TOOLS_SPEC)
    messages: list[BaseMessage] = [
        SystemMessage(content=build_shop_prompt(state.get("prefs") or {}))
    ]
    messages += list(state.get("messages") or [])
    ai = invoke_streaming(llm, messages)
    return {
        "messages": [ai],
        "usage": merge_usage(state.get("usage"), usage_of(ai)),
        "steps": state.get("steps", 0) + 1,
    }


def _run_tools(state: AgentState, config, allowed: list[str] | None = None) -> dict:
    """执行模型提出的 tool_calls（程序侧执行，模型只负责"提意图"）。"""
    last = (state.get("messages") or [])[-1]
    calls = _tool_calls_of(last)
    tool_messages: list[ToolMessage] = []
    tools_called = list(state.get("tools_called") or [])
    records = list(state.get("tool_records") or [])
    program_reply = state.get("program_reply")
    pending_add_reply = bool(state.get("pending_add_reply"))
    ctx = ToolContext(
        user_id=state.get("user_id", "anonymous"),
        session_id=state.get("session_id", ""),
        last_user_text=state.get("last_user_text", ""),
        prefs=state.get("prefs") or {},
        records=records,  # 同一个 list 对象：循环里 append 后工具也能看到
    )

    with session_scope() as db:
        for call in calls:
            name = call["name"]
            args = call["args"] or {}
            if allowed is not None and name not in allowed:
                outcome = ToolOutcome(
                    result={"error": f"当前 Agent 不允许调用工具：{name}"}
                )
            else:
                try:
                    outcome = dispatch(db, ctx, name, args)
                except Exception as exc:  # 工具异常不能让会话崩掉
                    logger.warning("工具 %s 执行失败：%s", name, exc, exc_info=True)
                    outcome = ToolOutcome(result={"error": f"工具执行失败：{exc}"})
            content = outcome_to_json(outcome)
            tool_messages.append(
                ToolMessage(content=content, tool_call_id=call["id"], name=name)
            )
            tools_called.append(name)
            records.append({"tool": name, "args": args, "result": outcome.result})
            _emit(config, {"type": "tool", "name": name, "args": args,
                           "result": outcome.result})
            if outcome.gate:
                _emit(config, {"type": "gate", "gate": outcome.gate})
                _trace(db, state, "gate", tool=name, result=outcome.gate,
                       step=state.get("steps", 0))
            _trace(db, state, "tool", tool=name, args=args, result=content,
                   step=state.get("steps", 0))
            if outcome.program_reply:
                program_reply = outcome.program_reply
            elif name == "add_to_cart" and pending_add_reply:
                result = outcome.result or {}
                cart = result.get("cart") or []
                if result.get("ok") and cart:
                    line = cart[-1]
                    program_reply = (
                        f"已为您加购 {line['qty']} 件{line['name']}，"
                        f"单价 {line['unit_price']} 元。"
                    )
                    pending_add_reply = False

    return {
        "messages": tool_messages,
        "tools_called": tools_called,
        "tool_records": records,
        "program_reply": program_reply,
        "pending_add_reply": pending_add_reply,
    }


def shop_tools(state: AgentState, config=None) -> dict:
    """导购工具执行节点（含 create_order 确认闸门）。"""
    return _run_tools(state, config)


def kb_llm(state: AgentState, config=None) -> dict:
    """知识问答 Agent：只允许用检索工具。"""
    specs = [t for t in TOOLS_SPEC if t["function"]["name"] in KB_TOOL_NAMES]
    llm = build_llm().bind_tools(specs)
    messages: list[BaseMessage] = [SystemMessage(content=KB_PROMPT)]
    messages += list(state.get("messages") or [])
    ai = invoke_streaming(llm, messages)
    return {
        "messages": [ai],
        "usage": merge_usage(state.get("usage"), usage_of(ai)),
        "steps": state.get("steps", 0) + 1,
    }


def kb_tools(state: AgentState, config=None) -> dict:
    """知识库检索工具执行节点。"""
    return _run_tools(state, config, allowed=KB_TOOL_NAMES)


def aftersales(state: AgentState, config=None) -> dict:
    """售后分流：确定性转人工话术，零 LLM 调用、零编造。"""
    _emit(config, {"type": "reply", "source": "aftersales"})
    with session_scope() as db:
        _trace(db, state, "aftersales", result=AFTERSALES_REPLY)
    return {"program_reply": AFTERSALES_REPLY}


def refuse(state: AgentState, config=None) -> dict:
    """纯拒绝句：确定性话术，零 LLM 调用（省一次调用，也避免话术漂移）。"""
    _emit(config, {"type": "reply", "source": "refuse"})
    with session_scope() as db:
        _trace(db, state, "refuse", result=REFUSE_REPLY)
    return {"program_reply": REFUSE_REPLY}


def chitchat(state: AgentState, config=None) -> dict:
    """闲聊兜底：礼貌拉回业务，不编造事实。"""
    llm = build_llm(max_tokens=200)
    messages = [
        SystemMessage(content=CHITCHAT_PROMPT),
        HumanMessage(content=state.get("last_user_text", "")),
    ]
    ai = invoke_streaming(llm, messages)
    return {
        "messages": [ai],
        "usage": merge_usage(state.get("usage"), usage_of(ai)),
        "steps": state.get("steps", 0) + 1,
    }


def truthfulness_node(state: AgentState, config=None) -> dict:
    """操作真实性对账：声明与工具记录不一致就回灌纠偏（每轮最多两次）。"""
    answer = _last_ai_content(state)
    detail = truthfulness.check_detailed(
        state.get("last_user_text", ""),
        answer,
        state.get("tools_called") or [],
        state.get("tool_records") or [],
    )
    if not detail or state.get("corrections", 0) >= MAX_CORRECTIONS:
        return {"needs_correction": False}
    kind, correction = detail
    _emit(config, {"type": "correction", "kind": kind, "message": correction})
    with session_scope() as db:
        _trace(db, state, "correction", result=f"{kind}: {correction}",
               step=state.get("steps", 0))
    return {
        "messages": [HumanMessage(content=correction)],
        "corrections": state.get("corrections", 0) + 1,
        "needs_correction": True,
        # 只有"必须补调加购"才让程序侧在补调成功后用确定性话术收尾
        "pending_add_reply": kind == "force_add",
    }


def price_audit(state: AgentState, config=None) -> dict:
    """计价审计：回答里的金额必须来自本轮工具记录，否则重写或兜底。"""
    if state.get("program_reply"):
        # 闸门/转人工话术由程序生成，金额天然来自工具，无需审计
        return {"audit": {"passed": True, "skipped": "program_reply"}}

    answer = _last_ai_content(state)
    records = state.get("tool_records") or []
    # 顾客自己说出口的金额（如"预算 200 元"）是复述，不算价格幻觉
    extra_allowed = set(audit_mod.extract_money(state.get("last_user_text", "")))
    budget = (state.get("prefs") or {}).get("budget")
    if isinstance(budget, (int, float)):
        extra_allowed.add(round(float(budget), 2))
    # 促销规则本身是门店事实（"满 300 减 50""优惠上限 100 元"），允许复述
    with session_scope() as db:
        extra_allowed |= {round(float(value), 2) for value in load_rules(db).values()}
    result = audit_mod.audit(answer, records, extra_allowed=extra_allowed)
    usage = state.get("usage") or {}

    if result["passed"]:
        return {"audit": result}

    _emit(config, {"type": "audit", "passed": False, "violations": result["violations"]})
    with session_scope() as db:
        _trace(db, state, "audit", result=json.dumps(result, ensure_ascii=False),
               step=state.get("steps", 0))

    # 交给审计 Agent 重写一次
    try:
        llm = build_llm(temperature=0.0)
        prompt = (
            f"合法金额清单：{result['allowed']}\n\n"
            f"需要修正的原回答：{answer}"
        )
        ai = invoke_streaming(
            llm, [SystemMessage(content=AUDIT_PROMPT), HumanMessage(content=prompt)]
        )
        usage = merge_usage(usage, usage_of(ai))
        rewritten = text_of(ai).strip()
        recheck = audit_mod.audit(rewritten, records, extra_allowed=extra_allowed)
        if rewritten and recheck["passed"]:
            return {"messages": [AIMessage(content=rewritten)], "usage": usage,
                    "audit": recheck}
    except Exception as exc:
        logger.warning("计价审计重写失败：%s", exc, exc_info=True)

    # 重写仍不合格：退回确定性话术，保证报价数字只来自工具
    return {
        "program_reply": _deterministic_price_reply(records),
        "usage": usage,
        "audit": result,
    }


def finalize(state: AgentState, config=None) -> dict:
    """收尾：确定最终回答、写入对话审计表。"""
    answer = state.get("program_reply") or _last_ai_content(state) or FALLBACK_TIMEOUT
    with session_scope() as db:
        _ensure_session(db, state)
        session_id = state.get("session_id", "")
        db.add(
            ChatMessage(
                session_id=session_id, role="user",
                content=state.get("last_user_text", ""),
            )
        )
        db.add(ChatMessage(session_id=session_id, role="assistant", content=answer))
    _emit(config, {"type": "answer", "answer": answer})
    return {"messages": [AIMessage(content=answer)], "answer": answer}


# ---------------------------------------------------------------------------
# 条件边
# ---------------------------------------------------------------------------
def route_after_router(state: AgentState) -> str:
    """按意图分发到对应 Agent；纯拒绝句走确定性话术。"""
    intent = state.get("intent", "shopping")
    if intent == "shopping" and REFUSE_SHORTCUT_RE.search(
        state.get("last_user_text", "")
    ):
        return "refuse"
    return {
        "shopping": "shop_llm",
        "kb": "kb_llm",
        "aftersales": "aftersales",
        "chitchat": "chitchat",
    }.get(intent, "shop_llm")


def route_after_shop_llm(state: AgentState) -> str:
    """有 tool_calls 去执行；否则先做真实性对账。"""
    last = (state.get("messages") or [])[-1]
    if _tool_calls_of(last):
        return "shop_tools"
    if state.get("steps", 0) >= settings.agent_max_steps:
        return "finalize"
    return "truthfulness"


def route_after_shop_tools(state: AgentState) -> str:
    """闸门/纠偏话术直接收尾；否则回到模型继续决策。"""
    if state.get("program_reply"):
        return "finalize"
    if state.get("steps", 0) >= settings.agent_max_steps:
        return "finalize"
    return "shop_llm"


def route_after_kb_llm(state: AgentState) -> str:
    """知识问答：有检索就去查，查完交给计价审计兜底。"""
    last = (state.get("messages") or [])[-1]
    if _tool_calls_of(last):
        return "kb_tools"
    if state.get("steps", 0) >= settings.agent_max_steps:
        return "finalize"
    return "price_audit"


def route_after_kb_tools(state: AgentState) -> str:
    """检索结果回填后让模型组织答案。"""
    if state.get("steps", 0) >= settings.agent_max_steps:
        return "finalize"
    return "kb_llm"


def route_after_truthfulness(state: AgentState) -> str:
    """需要纠偏就回模型重做，否则进入计价审计。"""
    return "shop_llm" if state.get("needs_correction") else "price_audit"


# ---------------------------------------------------------------------------
# 组图
# ---------------------------------------------------------------------------
def build_graph(checkpointer=None):
    """组装并编译多 Agent 图。

    Args:
        checkpointer: LangGraph 检查点（生产用 PostgresSaver，测试用 MemorySaver）。

    Returns:
        CompiledGraph: 可 invoke / stream 的图。
    """
    graph = StateGraph(AgentState)
    graph.add_node("prepare", prepare)
    graph.add_node("router", router)
    graph.add_node("shop_llm", shop_llm)
    graph.add_node("shop_tools", shop_tools)
    graph.add_node("kb_llm", kb_llm)
    graph.add_node("kb_tools", kb_tools)
    graph.add_node("aftersales", aftersales)
    graph.add_node("refuse", refuse)
    graph.add_node("chitchat", chitchat)
    graph.add_node("truthfulness", truthfulness_node)
    graph.add_node("price_audit", price_audit)
    graph.add_node("finalize", finalize)

    graph.add_edge(START, "prepare")
    graph.add_edge("prepare", "router")
    graph.add_conditional_edges(
        "router",
        route_after_router,
        {
            "shop_llm": "shop_llm",
            "kb_llm": "kb_llm",
            "aftersales": "aftersales",
            "chitchat": "chitchat",
            "refuse": "refuse",
        },
    )
    graph.add_conditional_edges(
        "shop_llm",
        route_after_shop_llm,
        {"shop_tools": "shop_tools", "truthfulness": "truthfulness",
         "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "shop_tools",
        route_after_shop_tools,
        {"shop_llm": "shop_llm", "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "kb_llm",
        route_after_kb_llm,
        {"kb_tools": "kb_tools", "price_audit": "price_audit",
         "finalize": "finalize"},
    )
    graph.add_conditional_edges(
        "kb_tools",
        route_after_kb_tools,
        {"kb_llm": "kb_llm", "finalize": "finalize"},
    )
    graph.add_edge("aftersales", "finalize")
    graph.add_edge("refuse", "finalize")
    graph.add_edge("chitchat", "price_audit")
    graph.add_conditional_edges(
        "truthfulness",
        route_after_truthfulness,
        {"shop_llm": "shop_llm", "price_audit": "price_audit"},
    )
    graph.add_edge("price_audit", "finalize")
    graph.add_edge("finalize", END)

    return graph.compile(checkpointer=checkpointer)
