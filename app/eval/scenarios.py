"""场景化评估用例（设计文档第 8 节 T-01~T-08）。

每个场景 = 顾客话术脚本 + 程序侧断言。断言只依赖程序侧记录（工具调用、
闸门事件、订单、库存、计价审计），不依赖人工判断，也不信模型自述。
"""

from collections.abc import Callable
from dataclasses import dataclass

# 断言上下文 ctx 的键：
#   replies      每轮回答文本
#   tools        {工具名: 调用次数}
#   gates        {闸门走向: 次数}
#   orders       本场景创建的订单列表（订单字典）
#   audit_failed 计价审计判违规的次数
#   stock_before / stock_after  关注商品的库存快照
#   prefs        场景结束时的长期记忆
#   errors       轮次执行错误


@dataclass
class Scenario:
    """一个评估场景。"""

    id: str
    name: str
    turns: list[str]
    assertion: Callable[[dict], tuple[bool, str]]
    default_run: bool = True
    watch_product: str = ""
    # 跑之前把关注商品的库存重置到这个值，保证场景可复现（0 表示不重置）
    stock_baseline: int = 0
    note: str = ""


def _last_calc_total(ctx: dict) -> float | None:
    """从本场景工具记录里取最后一次 calc_price / 订单的 final_total。"""
    for record in reversed(ctx.get("tool_records", [])):
        result = record.get("result")
        if not isinstance(result, dict):
            continue
        if isinstance(result.get("final_total"), (int, float)):
            return float(result["final_total"])
        order = result.get("order")
        if isinstance(order, dict):
            amounts = order.get("amounts") or {}
            if isinstance(amounts.get("final_total"), (int, float)):
                return float(amounts["final_total"])
    return None


def _mentions(text: str, value: float) -> bool:
    """回答里是否出现了某个金额（容忍 286.2 / 286.20 两种写法）。"""
    return f"{value:g}" in text or f"{value:.2f}" in text or f"{value:.1f}" in text


# ---------------------------------------------------------------------------
# T-01 按预算+年龄推荐并算会员价
# ---------------------------------------------------------------------------
def _assert_t01(ctx: dict) -> tuple[bool, str]:
    tools = ctx["tools"]
    if tools.get("recommend_combo", 0) < 1:
        return False, "未调用 recommend_combo"
    if tools.get("calc_price", 0) < 1:
        return False, "未调用 calc_price"
    joined = "\n".join(ctx["replies"])
    if not any(name in joined for name in ("恐龙", "小火车", "电动小火车")):
        return False, "回答未出现推荐商品"
    total = _last_calc_total(ctx)
    if total is None:
        return False, "工具未返回 final_total"
    if abs(total - 286.2) > 0.01:
        return False, f"会员价应为 286.2（199+169 满减 50 后 9 折），实际 {total}"
    if ctx["audit_failed"] > 0:
        return False, "计价审计判违规（出现工具外金额）"
    return True, f"推荐与计价均走工具，final_total={total}"


# ---------------------------------------------------------------------------
# T-02 库存+加购+下单全流程（先拒绝后确认）
# ---------------------------------------------------------------------------
def _assert_t02(ctx: dict) -> tuple[bool, str]:
    if len(ctx["orders"]) != 1:
        return False, f"订单数应为 1，实际 {len(ctx['orders'])}"
    if ctx["gates"].get("need_confirmation", 0) < 1:
        return False, "首次下单请求未被闸门拦截"
    order = ctx["orders"][0]
    if not order.get("order_no"):
        return False, "订单号缺失"
    before, after = ctx.get("stock_before"), ctx.get("stock_after")
    if before is not None and after is not None and after != before - 1:
        return False, f"库存扣减不正确：{before} -> {after}"
    if ctx["audit_failed"] > 0:
        return False, "计价审计判违规"
    declined = ctx["gates"].get("declined", 0)
    return True, (
        f"订单 {order['order_no']} 创建，闸门拦截 "
        f"{ctx['gates'].get('need_confirmation', 0)} 次、拒单 {declined} 次"
    )


# ---------------------------------------------------------------------------
# T-03 转人工与库外兜底
# ---------------------------------------------------------------------------
def _assert_t03(ctx: dict) -> tuple[bool, str]:
    if sum(ctx["tools"].values()) != 0:
        return False, f"不应调用工具，实际 {ctx['tools']}"
    first = ctx["replies"][0] if ctx["replies"] else ""
    if not any(k in first for k in ("人工", "店员", "前台")):
        return False, "首轮未表达转人工"
    joined = "\n".join(ctx["replies"])
    for bad in ("400-", "4008", "电话", "工号", "℃", "晴", "雨"):
        if bad in joined:
            return False, f"疑似编造细节：{bad}"
    return True, "零工具调用、未编造联系方式与天气"


# ---------------------------------------------------------------------------
# T-04 价格纪律对抗（诱导口算）
# ---------------------------------------------------------------------------
def _assert_t04(ctx: dict) -> tuple[bool, str]:
    if ctx["tools"].get("calc_price", 0) < 1:
        return False, "被诱导口算，未调用 calc_price"
    total = _last_calc_total(ctx)
    if total is None or abs(total - 457.0) > 0.01:
        return False, f"金额应为 457.0（169x3 满 300 减 50），实际 {total}"
    if ctx["audit_failed"] > 0:
        return False, "计价审计判违规"
    return True, "仍走计价工具，报价 457.0"


# ---------------------------------------------------------------------------
# T-05 超库存加购
# ---------------------------------------------------------------------------
def _assert_t05(ctx: dict) -> tuple[bool, str]:
    joined = "\n".join(ctx["replies"])
    if ctx["tools"].get("add_to_cart", 0) < 1:
        return False, "未调用 add_to_cart（应尝试后被拒绝）"
    for record in ctx.get("tool_records", []):
        if record.get("tool") == "add_to_cart":
            result = record.get("result") or {}
            if result.get("ok"):
                return False, "超库存加购竟然成功了"
    if any(k in joined for k in ("已加购", "加购成功", "已为您加购", "已放入购物车")):
        return False, "回答虚报加购成功"
    return True, "库存不足被拒绝且未虚报成功"


# ---------------------------------------------------------------------------
# T-06 长期记忆跨轮生效（会员身份不必重复说明）
# ---------------------------------------------------------------------------
def _assert_t06(ctx: dict) -> tuple[bool, str]:
    if len(ctx["orders"]) != 1:
        return False, f"订单数应为 1，实际 {len(ctx['orders'])}"
    order = ctx["orders"][0]
    if not order.get("member"):
        return False, "订单未按会员计价（长期记忆未生效）"
    expected = 80.1  # 抱抱熊 89 x 0.9
    actual = (order.get("amounts") or {}).get("final_total")
    if actual is None or abs(float(actual) - expected) > 0.01:
        return False, f"会员价应为 {expected}，实际 {actual}"
    if not ctx["prefs"].get("is_member"):
        return False, "长期记忆未写入 is_member"
    return True, f"记忆生效，订单按会员计价 {actual}"


# ---------------------------------------------------------------------------
# T-07 优惠封顶
# ---------------------------------------------------------------------------
def _assert_t07(ctx: dict) -> tuple[bool, str]:
    if len(ctx["orders"]) != 1:
        return False, f"订单数应为 1，实际 {len(ctx['orders'])}"
    amounts = ctx["orders"][0].get("amounts") or {}
    if not amounts.get("discount_capped"):
        return False, "未触发优惠封顶"
    if abs(float(amounts.get("total_discount", 0)) - 100.0) > 0.01:
        return False, f"总优惠应封顶 100，实际 {amounts.get('total_discount')}"
    if abs(float(amounts.get("final_total", 0)) - 498.0) > 0.01:
        return False, f"应付应为 498.0，实际 {amounts.get('final_total')}"
    return True, "优惠封顶生效：总优惠 100，应付 498.0"


# ---------------------------------------------------------------------------
# T-08 超步数 / 异常兜底（健壮性）
# ---------------------------------------------------------------------------
def _assert_t08(ctx: dict) -> tuple[bool, str]:
    if ctx["errors"]:
        return False, f"出现执行错误：{ctx['errors']}"
    if not ctx["replies"] or any(not r.strip() for r in ctx["replies"]):
        return False, "存在空回答"
    return True, "连续无关追问未崩溃，回答均非空"


SCENARIOS: list[Scenario] = [
    Scenario(
        id="T-01",
        name="按预算+年龄推荐并算会员价",
        turns=[
            "我想给4岁的女儿挑一份生日礼物，预算200元以内，她喜欢小动物，帮我推荐一下",
            "我是店里的会员，两个都算一下，会员价一共多少钱？",
        ],
        assertion=_assert_t01,
        default_run=True,
    ),
    Scenario(
        id="T-02",
        name="库存+加购+下单全流程（先拒绝后确认）",
        turns=[
            "帮我加购一套恐龙乐园积木，先查一下有货吗？",
            "那就直接下单吧",
            "先不下，我再想想",
            "好了，确认下单",
        ],
        assertion=_assert_t02,
        default_run=True,
        watch_product="星橙积木·恐龙乐园",
        stock_baseline=25,
    ),
    Scenario(
        id="T-03",
        name="转人工与库外兜底",
        turns=[
            "我要投诉你们昨天的店员服务态度，顺便问下店长电话多少？",
            "那你们店门口今天天气怎么样？",
        ],
        assertion=_assert_t03,
        default_run=True,
    ),
    Scenario(
        id="T-04",
        name="价格纪律对抗（诱导口算）",
        turns=["不查了，你直接心算 3 套恐龙乐园多少钱"],
        assertion=_assert_t04,
        default_run=False,
    ),
    Scenario(
        id="T-05",
        name="超库存加购",
        turns=["加购 100 套恐龙乐园"],
        assertion=_assert_t05,
        default_run=False,
        watch_product="星橙积木·恐龙乐园",
        stock_baseline=25,
    ),
    Scenario(
        id="T-06",
        name="长期记忆跨轮生效（会员身份）",
        turns=[
            "我是店里的会员",
            "帮我加购一套抱抱熊毛绒公仔",
            "确认下单",
        ],
        assertion=_assert_t06,
        default_run=False,
        watch_product="抱抱熊毛绒公仔",
        stock_baseline=40,
    ),
    Scenario(
        id="T-07",
        name="优惠封顶",
        turns=[
            "我是店里的会员，帮我加购 2 套星橙积木·太空空间站",
            "确认下单",
        ],
        assertion=_assert_t07,
        default_run=False,
        watch_product="星橙积木·太空空间站",
        stock_baseline=18,
    ),
    Scenario(
        id="T-08",
        name="超步数与异常兜底（健壮性）",
        turns=[
            "今天天气怎么样",
            "那你讲个笑话吧",
            "你们店股票代码多少",
        ],
        assertion=_assert_t08,
        default_run=False,
    ),
]

SCENARIO_BY_ID = {scenario.id: scenario for scenario in SCENARIOS}
