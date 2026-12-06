"""安全防线测试：确认闸门、真实性校验、计价审计、意图路由。"""

from app.agent import audit as audit_mod
from app.agent import gate, truthfulness
from app.agent.graph import rule_route


# ---------------------------------------------------------------------------
# 确认闸门
# ---------------------------------------------------------------------------
def test_gate_confirm():
    assert gate.judge("好了，确认下单") == gate.EXECUTED
    assert gate.judge("确定下单") == gate.EXECUTED
    assert gate.judge("就这么定") == gate.EXECUTED


def test_gate_refuse_wins_over_confirm():
    """拒绝优先：'先不下'里的'确定'子串不能被误判成确认。"""
    assert gate.judge("先不下，我再想想") == gate.DECLINED
    assert gate.judge("不确定，先不要了") == gate.DECLINED
    assert gate.judge("取消下单") == gate.DECLINED


def test_gate_needs_confirmation():
    assert gate.judge("那就直接下单吧") == gate.NEED_CONFIRMATION
    assert gate.judge("帮我看看这个") == gate.NEED_CONFIRMATION
    assert gate.judge("") == gate.NEED_CONFIRMATION


# ---------------------------------------------------------------------------
# 操作真实性校验
# ---------------------------------------------------------------------------
def test_truthfulness_add_intent_without_tool():
    correction = truthfulness.check("帮我加购一套恐龙乐园", "好的", ["check_inventory"])
    assert correction is not None
    assert "add_to_cart" in correction


def test_truthfulness_claim_without_tool():
    correction = truthfulness.check("这个怎么样", "已为您加购成功", [])
    assert correction is not None


def test_truthfulness_ok_when_tool_called():
    assert truthfulness.check("帮我加购一套", "已加购", ["add_to_cart"]) is None


def test_truthfulness_confirm_without_create_order():
    correction = truthfulness.check("确认下单", "好的", ["add_to_cart"])
    assert correction is not None
    assert "create_order" in correction


def test_truthfulness_refuse_needs_no_tool():
    assert truthfulness.check("先不下", "好的", []) is None


def test_truthfulness_price_intent_needs_calc():
    detail = truthfulness.check_detailed("帮我算一下多少钱", "大概 169 元", [])
    assert detail is not None
    assert detail[0] == "price"
    assert "calc_price" in detail[1]


def test_truthfulness_claim_without_intent_does_not_force_add():
    """顾客没要求加购，模型却声称已加购：应撤回说法，而不是替顾客下单。"""
    detail = truthfulness.check_detailed("这个玩具怎么样", "已为您加购成功", [])
    assert detail is not None
    assert detail[0] == "claim"


def test_truthfulness_stock_blocked_tells_truth():
    records = [
        {"tool": "add_to_cart", "result": {"error": "库存不足：当前库存 25"}}
    ]
    detail = truthfulness.check_detailed(
        "加购 100 套", "已为您加购成功", ["add_to_cart"], records
    )
    assert detail is not None
    assert detail[0] == "stock"


def test_truthfulness_add_ok_with_records():
    records = [{"tool": "add_to_cart", "result": {"ok": True, "cart": []}}]
    assert (
        truthfulness.check("帮我加购一套", "已加购", ["add_to_cart"], records) is None
    )


def test_truthfulness_stock_query_requires_tool():
    """问库存却没查工具：必须先查，不能凭印象报数。"""
    detail = truthfulness.check_detailed("恐龙乐园有货吗", "有货，共 12 件", [])
    assert detail is not None
    assert detail[0] == "stock_query"


def test_truthfulness_stock_claim_without_intent():
    """顾客没问库存，但回答里报了库存数字，同样要拦。"""
    detail = truthfulness.check_detailed("这个怎么样", "目前库存 12 件", [])
    assert detail is not None
    assert detail[0] == "stock_query"


def test_truthfulness_stock_ok_with_tool():
    assert (
        truthfulness.check("恐龙乐园有货吗", "有货，共 25 件", ["check_inventory"])
        is None
    )


def test_requested_qty_from_text():
    from app.agent.tools import _requested_qty

    assert _requested_qty("加购 100 套恐龙乐园") == 100
    assert _requested_qty("帮我加购 3 套") == 3
    assert _requested_qty("帮我加购一套恐龙乐园") is None
    assert _requested_qty("2 套积木和 1 个画板") is None  # 多数量不做约束


# ---------------------------------------------------------------------------
# 计价审计
# ---------------------------------------------------------------------------
def test_audit_allows_tool_money():
    records = [
        {"tool": "calc_price", "result": {"subtotal": 169.0, "final_total": 152.1}}
    ]
    result = audit_mod.audit("应付 152.1 元，原价 169 元", records)
    assert result["passed"] is True
    assert result["violations"] == []


def test_audit_flags_hallucinated_price():
    records = [{"tool": "calc_price", "result": {"final_total": 152.1}}]
    result = audit_mod.audit("应付 999 元", records)
    assert result["passed"] is False
    assert 999.0 in result["violations"]


def test_audit_allows_customer_stated_budget():
    """顾客自己说的"预算 200 元"是复述，不算价格幻觉。"""
    records = [{"tool": "calc_price", "result": {"final_total": 152.1}}]
    result = audit_mod.audit(
        "在您预算 200 元以内，应付 152.1 元", records, extra_allowed={200.0}
    )
    assert result["passed"] is True


def test_audit_ignores_non_money_numbers():
    """'4岁''25件'不是金额，不应误报。"""
    records = [{"tool": "check_inventory", "result": {"stock": 25}}]
    result = audit_mod.audit("适合4岁孩子，库存25件", records)
    assert result["passed"] is True


def test_audit_collects_nested_money():
    records = [
        {
            "tool": "create_order",
            "result": {
                "status": "created",
                "order": {"amounts": {"final_total": 286.2}},
            },
        }
    ]
    allowed = audit_mod.collect_allowed_money(records)
    assert 286.2 in allowed


# ---------------------------------------------------------------------------
# 意图路由
# ---------------------------------------------------------------------------
def test_rule_route():
    assert rule_route("帮我推荐适合4岁的玩具") == "shopping"
    assert rule_route("退换货政策是什么") == "kb"
    assert rule_route("我要投诉你们店员") == "aftersales"
    assert rule_route("今天天气怎么样") == "chitchat"
    assert rule_route("先不下，我再想想") == "shopping"  # 交易动作句走规则，不耗 LLM
    assert rule_route("好了，确认下单") == "shopping"
    assert rule_route("随便聊聊") is None  # 规则判不了，交给 LLM 兜底
