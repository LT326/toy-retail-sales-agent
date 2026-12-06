"""多 Agent 图的端到端测试：工具闭环、确认闸门、真实性纠偏、计价审计。

模型用脚本化替身（tests/fakes.py），其余环节（工具执行、闸门、审计、落库）
全部走真实代码 —— 这正是"约束在程序侧"的验证方式。
"""

import pytest
from langgraph.checkpoint.memory import MemorySaver

from app.agent import runtime
from app.agent.graph import REFUSE_REPLY, build_graph
from app.agent.llm import set_llm_factory
from app.agent.prompts import AFTERSALES_REPLY
from app.agent.runtime import run_turn
from app.domain import cart as cart_domain
from app.domain.pricing import find_product
from app.models import ChatMessage, Order, TraceEvent
from app.rag.ingest import ingest_text
from tests.fakes import FakeLLM, ai, call, factory_for


@pytest.fixture()
def agent(session_factory):
    """编译一张带内存检查点的图，并装上假模型。"""
    fake = FakeLLM([])
    set_llm_factory(factory_for(fake))
    runtime.set_graph(build_graph(checkpointer=MemorySaver()))
    yield fake
    set_llm_factory(None)
    runtime.set_graph(None)


def _events_of(result: dict, etype: str) -> list[dict]:
    return [e for e in result["events"] if e.get("type") == etype]


# ---------------------------------------------------------------------------
# 场景：查库存 -> 加购 -> 下单被拦 -> 拒绝 -> 确认下单
# ---------------------------------------------------------------------------
def test_full_order_flow_with_gate(agent, db):
    fake = agent
    session_id = "s-order"

    # 第 1 轮：查库存 + 加购
    fake.responses.extend(
        [
            ai(
                tool_calls=[
                    call("check_inventory", {"name": "恐龙乐园积木", "need_qty": 1}, "c1"),
                    call("add_to_cart", {"name": "恐龙乐园积木", "qty": 1}, "c2"),
                ]
            ),
            ai("已为您加购 1 套星橙积木·恐龙乐园，单价 169 元。"),
        ]
    )
    first = run_turn("u1", session_id, "帮我加购一套恐龙乐园积木，先查一下有货吗？")
    assert "加购" in first["answer"]
    assert cart_domain.cart_summary(db, "u1")[0]["qty"] == 1

    # 第 2 轮：直接下单 -> 闸门拦截（顾客原话没有"确认"）
    fake.responses.extend([ai(tool_calls=[call("create_order", {}, "c3")])])
    second = run_turn("u1", session_id, "那就直接下单吧")
    assert "确认" in second["answer"]
    assert _events_of(second, "gate")[0]["gate"] == "need_confirmation"
    assert db.query(Order).count() == 0

    # 第 3 轮：纯拒绝句 -> 确定性话术，不消耗模型调用
    third = run_turn("u1", session_id, "先不下，我再想想")
    assert third["answer"] == REFUSE_REPLY
    assert db.query(Order).count() == 0
    assert cart_domain.cart_summary(db, "u1")  # 购物车保留

    # 第 4 轮：明确确认 -> 放行
    fake.responses.extend([ai(tool_calls=[call("create_order", {}, "c4")])])
    fourth = run_turn("u1", session_id, "好了，确认下单")
    assert "订单已创建" in fourth["answer"]
    assert db.query(Order).count() == 1
    assert find_product(db, "恐龙乐园").stock == 24
    assert cart_domain.cart_summary(db, "u1") == []

    # 审计留痕：闸门事件与对话消息都落库
    gates = db.query(TraceEvent).filter(TraceEvent.event_type == "gate").all()
    assert {g.result for g in gates} >= {"need_confirmation", "executed"}
    assert db.query(ChatMessage).filter(ChatMessage.session_id == session_id).count() == 8


# ---------------------------------------------------------------------------
# 场景：模型口算价格 -> 计价审计拦截并重写
# ---------------------------------------------------------------------------
def test_price_audit_rewrites_hallucination(agent):
    fake = agent
    fake.responses.extend(
        [
            ai(
                tool_calls=[
                    call(
                        "calc_price",
                        {"items": [{"name": "恐龙乐园", "qty": 1}], "member": False},
                        "c1",
                    )
                ]
            ),
            ai("一共 999 元，很划算。"),  # 模型口算/幻觉
            ai("应付 169 元。"),  # 审计 Agent 重写
        ]
    )
    result = run_turn("u1", "s-audit", "帮我算一下恐龙乐园多少钱")
    assert "999" not in result["answer"]
    assert "169" in result["answer"]
    assert _events_of(result, "audit")[0]["passed"] is False
    assert result["audit"]["passed"] is True


# ---------------------------------------------------------------------------
# 场景：售后投诉 -> 零 LLM 调用的确定性转人工
# ---------------------------------------------------------------------------
def test_aftersales_is_deterministic(agent):
    fake = agent  # 没有任何预设回复：一旦调模型就会抛错
    result = run_turn("u1", "s-after", "我要投诉你们昨天的店员服务态度")
    assert result["answer"] == AFTERSALES_REPLY
    assert fake.calls == []
    assert result["tools"] == []


# ---------------------------------------------------------------------------
# 场景：政策问题 -> 走 RAG 检索工具
# ---------------------------------------------------------------------------
def test_kb_flow_uses_retrieve_tool(agent, db):
    ingest_text(
        db,
        "退换货政策",
        "# 退换货政策\n\n## 退货条件\n\n商品自购买之日起 7 日内可申请退货。\n",
    )
    fake = agent
    fake.responses.extend(
        [
            ai(tool_calls=[call("retrieve_kb", {"query": "退换货要几天", "top_k": 3}, "c1")]),
            ai("根据门店政策[1]，商品 7 日内可申请退货。"),
        ]
    )
    result = run_turn("u1", "s-kb", "退换货要几天？")
    assert result["intent"] == "kb"
    assert "retrieve_kb" in result["tools"]
    assert "7" in result["answer"]


# ---------------------------------------------------------------------------
# 场景：模型声称已加购但没调工具 -> 真实性纠偏强制补调
# ---------------------------------------------------------------------------
def test_truthfulness_correction_forces_tool(agent, db):
    fake = agent
    fake.responses.extend(
        [
            ai("已为您加购抱抱熊毛绒公仔。"),  # 谎报
            ai(tool_calls=[call("add_to_cart", {"name": "抱抱熊毛绒公仔", "qty": 1}, "c1")]),
            ai("这句不该被用到"),  # 纠偏后的加购由程序侧话术收尾，省一次调用
        ]
    )
    result = run_turn("u1", "s-truth", "帮我加购一套抱抱熊毛绒公仔")
    assert _events_of(result, "correction"), "应触发真实性纠偏"
    assert cart_domain.cart_summary(db, "u1")[0]["name"] == "抱抱熊毛绒公仔"
    # 确定性话术收尾：只用了 2 次模型调用，第 3 条预设回复没被消费
    assert len(fake.calls) == 2
    assert "已为您加购" in result["answer"]
    assert "89" in result["answer"]  # 单价来自工具返回


# ---------------------------------------------------------------------------
# 场景：闲聊兜底
# ---------------------------------------------------------------------------
def test_chitchat_pulls_back_to_business(agent):
    fake = agent
    fake.responses.extend([ai("这块我帮不上忙，可以聊聊给孩子的玩具。")])
    result = run_turn("u1", "s-chat", "今天天气怎么样？")
    assert result["intent"] == "chitchat"
    assert result["tools"] == []
    assert result["answer"]


# ---------------------------------------------------------------------------
# 场景：未确认时模型伪造"顾客已确认" -> 闸门照样拦截
# ---------------------------------------------------------------------------
def test_gate_ignores_model_claims(agent, db):
    cart_domain.add_to_cart(db, "u2", "恐龙乐园", 1)
    db.commit()
    fake = agent
    fake.responses.extend(
        [ai(tool_calls=[call("create_order", {"member": True}, "c1")])]
    )
    # 顾客原话没有确认词，模型参数里却带了 member=True
    result = run_turn("u2", "s-fake", "帮我把这个下单吧")
    assert db.query(Order).count() == 0
    assert "确认" in result["answer"]


# ---------------------------------------------------------------------------
# 场景：顾客只询价 -> 必须走 calc_price，不得顺手加购
# ---------------------------------------------------------------------------
def test_price_intent_forces_calc_price(agent, db):
    fake = agent
    fake.responses.extend(
        [
            ai("大概 169 元吧。"),  # 既没调工具又想报价
            ai(
                tool_calls=[
                    call(
                        "calc_price",
                        {"items": [{"name": "恐龙乐园", "qty": 1}], "member": False},
                        "c1",
                    )
                ]
            ),
            ai("应付 169 元。"),
        ]
    )
    result = run_turn("u1", "s-price", "帮我算一下恐龙乐园多少钱")
    assert _events_of(result, "correction"), "询价未走工具应触发纠偏"
    assert "calc_price" in result["tools"]
    assert cart_domain.cart_summary(db, "u1") == []  # 询价不应加购


# ---------------------------------------------------------------------------
# 场景：超库存后模型擅自减量重试 -> 程序侧拦截
# ---------------------------------------------------------------------------
def test_add_to_cart_blocks_silent_qty_reduction(agent, db):
    fake = agent
    fake.responses.extend(
        [
            ai(tool_calls=[call("add_to_cart", {"name": "恐龙乐园", "qty": 100}, "c1")]),
            ai(tool_calls=[call("add_to_cart", {"name": "恐龙乐园", "qty": 25}, "c2")]),
            ai("当前库存只有 25 件，无法加购 100 件，需要按 25 件加购吗？"),
        ]
    )
    result = run_turn("u1", "s-stock", "加购 100 套恐龙乐园")
    assert cart_domain.cart_summary(db, "u1") == []  # 一次都没加成功
    assert result["answer"]
