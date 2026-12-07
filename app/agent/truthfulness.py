"""操作真实性校验：模型声明 vs 程序侧工具调用记录（设计文档 5.3）。

为什么需要它：提示词规则约束不了采样随机性 —— 实测出现过"没调 add_to_cart
却声称已加购"。判定只看程序侧记录与顾客原话，不信模型自述。
"""

import re

# 顾客提出加购意图
INTENT_ADD_RE = re.compile(r"加购|加入购物车|放入购物车|来一套|买一套|要一套")
# 模型回答声称已完成加购
CLAIM_ADD_RE = re.compile(r"加入购物车|已加购|加购成功|已放入购物车|为您加购")
# 顾客在询价或要求计算金额（价格纪律：这类问题必须走 calc_price）
PRICE_INTENT_RE = re.compile(
    r"多少钱|会员价|什么价|心算|口算|算一下|算算|应付|实付|优惠后|折后|一共多少"
)
# 顾客在问库存（需求 FR-05：报库存前必须先查询）
STOCK_INTENT_RE = re.compile(r"库存|有货|还有吗|多少件|剩多少|缺货|卖完了吗")
# 回答里出现了具体库存数字
STOCK_CLAIM_RE = re.compile(r"库存[^，。；\n]{0,12}?\d+\s*件|\d+\s*件[^，。；\n]{0,6}库存")
# 能提供真实库存数据的工具
STOCK_TOOLS = frozenset(
    {
        "check_inventory",
        "search_products",
        "get_product_detail",
        "get_bestsellers",
        "add_to_cart",
        "recommend_combo",
    }
)

from app.agent.gate import CONFIRM_RE, REFUSE_RE  # noqa: E402


def check_detailed(
    last_user_text: str,
    answer: str,
    tools_called: list[str],
    tool_records: list[dict] | None = None,
) -> tuple[str, str] | None:
    """校验回答与工具记录是否一致，返回 (纠偏类型, 纠偏指令)。

    纠偏类型决定程序侧的后续动作：
        force_add    顾客要求加购但没加成功 -> 必须补调 add_to_cart
        price        顾客询价但没走计价工具 -> 必须补调 calc_price
        stock_query  问库存/报库存数字但没查询 -> 必须先查 check_inventory
        stock        加购被库存挡下却声称成功 -> 必须如实告知库存
        claim        顾客没要求加购却声称已加购 -> 必须撤回说法
        order        顾客明确确认下单但没调工具 -> 必须调 create_order

    Args:
        last_user_text: 顾客最新原话。
        answer: 模型本轮最终回答。
        tools_called: 本轮调用过的工具名列表。
        tool_records: 本轮工具调用记录（用于判断加购是否真的成功）。

    Returns:
        tuple[str, str] | None: (类型, 指令)；一致则返回 None。
    """
    text = last_user_text or ""
    reply = answer or ""
    if tool_records is not None:
        # 只有"真的加成功"才算数：调用过但被库存拒绝，同样不能声称已加购
        add_ok = any(
            record.get("tool") == "add_to_cart"
            and (record.get("result") or {}).get("ok")
            for record in tool_records
        )
        stock_blocked = any(
            record.get("tool") == "add_to_cart"
            and "库存不足" in str((record.get("result") or {}).get("error", ""))
            for record in tool_records
        )
    else:
        add_ok = "add_to_cart" in tools_called
        stock_blocked = False

    has_add_intent = bool(INTENT_ADD_RE.search(text))
    claims_add = bool(CLAIM_ADD_RE.search(reply))
    wants_price = bool(PRICE_INTENT_RE.search(text))
    priced = "calc_price" in tools_called or "create_order" in tools_called

    # 1) 价格纪律优先：询价必须走计价工具，且不得把询价当成加购
    if wants_price and not priced:
        return (
            "price",
            "[系统提示] 顾客在询价或要求计算金额，但工具调用记录中没有 calc_price。"
            "禁止口算、心算或凭印象报价，也不得把询价当成加购。"
            "请立即调用 calc_price 计算，再用它返回的 final_total 回复顾客。",
        )
    # 1.5) 库存纪律：问库存或报库存数字前必须有查询工具的记录
    if (STOCK_INTENT_RE.search(text) or STOCK_CLAIM_RE.search(reply)) and not (
        set(tools_called) & STOCK_TOOLS
    ):
        return (
            "stock_query",
            "[系统提示] 顾客在问库存（或你的回答里报了库存数字），但本轮没有调用任何"
            "商品/库存查询工具。禁止凭印象报库存。请先调用 check_inventory 查询，"
            "再用工具返回的真实库存回复顾客。",
        )
    # 2) 顾客要求加购但没加成功
    if has_add_intent and not add_ok and not stock_blocked:
        return (
            "force_add",
            "[系统提示] 顾客提出了加购请求，但工具调用记录里没有成功的 add_to_cart。"
            "你不能声称已加购。请立即调用 add_to_cart 完成操作，"
            "再用工具返回的真实结果回复顾客。",
        )
    # 3) 声称已加购但实际没成功
    if claims_add and not add_ok:
        if stock_blocked:
            return (
                "stock",
                "[系统提示] 加购因库存不足失败了，你的回答不能声称已加购。"
                "请如实告知顾客当前库存与可加购数量，并询问是否按可用数量加购。",
            )
        return (
            "claim",
            "[系统提示] 你的回答声称已完成加购，但工具调用记录里没有成功的加购操作，"
            "而且顾客并没有要求加购。禁止虚报操作结果。"
            "请如实说明尚未加购，并询问顾客是否需要加购。",
        )
    # 4) 顾客明确确认下单但没调工具
    if (
        CONFIRM_RE.search(text)
        and not REFUSE_RE.search(text)
        and "create_order" not in tools_called
    ):
        return (
            "order",
            "[系统提示] 顾客已明确表达下单意愿。请调用 create_order 工具处理；"
            "顾客尚未明确确认时，确认闸门会返回待确认状态，你据其转述订单摘要即可。",
        )
    return None


def check(
    last_user_text: str,
    answer: str,
    tools_called: list[str],
    tool_records: list[dict] | None = None,
) -> str | None:
    """check_detailed 的便捷封装：只返回纠偏指令文本。"""
    detail = check_detailed(last_user_text, answer, tools_called, tool_records)
    return detail[1] if detail else None
