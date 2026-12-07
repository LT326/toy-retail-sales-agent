"""工具层：JSON Schema 注册表 + 程序侧执行入口。

与第 11 章的差别：
1. 工具实现全部落库（PostgreSQL），不再是内存字典；
2. 新增 retrieve_kb（RAG 检索，迭代方向 1）；
3. 新增 get_bestsellers（热销查询，销量来自 products.sales_count）；
4. create_order 的三种走向由 gate.py 判定，话术由程序生成。
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.agent import gate
from app.domain import cart as cart_domain
from app.domain import catalog, orders
from app.domain.pricing import calc_price

# ---------------------------------------------------------------------------
# 工具注册表（交给模型看的"说明书"）
# 显式标成 dict[str, Any]：每个工具的 parameters 结构各不相同，
# 不标的话 mypy 会把 t["function"] 推断成 Collection[str]，再取 ["name"] 就报错
# ---------------------------------------------------------------------------
TOOLS_SPEC: list[dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "search_products",
        "description": "按关键词、适用年龄、价格上限检索商品目录，返回命中的商品摘要列表"
                       "（按销量降序）。keyword 请传具体品类或标签（如：恐龙、积木、毛绒、礼物），"
                       "不要传「玩具」「最火」这类不携带商品信息的泛词；"
                       "返回 relaxed=true 表示没有直接匹配的商品、已放宽为在售商品，必须如实说明。",
        "parameters": {"type": "object", "properties": {
            "keyword": {
                "type": "string",
                "description": "关键词，如：恐龙、积木、礼物；可为空",
            },
            "age_group": {"type": "string", "description": "孩子年龄，如：4 或 4岁；可为空"},
            "max_price": {"type": "number", "description": "价格上限（元）；可为空"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "get_bestsellers",
        "description": "按销量降序查询热销商品，可按分类或标签过滤。"
                       "顾客问「最火/热门/爆款/销量最好/卖得最好」时必须调用本工具，"
                       "回答里的商品名称、价格、销量必须逐字来自返回结果，禁止编造或估算销量。",
        "parameters": {"type": "object", "properties": {
            "category": {
                "type": "string",
                "description": "分类或标签，如：礼物、积木；可为空表示全场",
            },
            "limit": {"type": "integer", "description": "返回条数，默认 3，最大 8"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "get_product_detail",
        "description": "查询单个商品的完整信息：描述、品类、适用年龄、单价、库存。",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "商品名称或名称片段，如：恐龙乐园"}},
            "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "check_inventory",
        "description": "查询商品当前库存件数，并判断是否满足需求量。",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "商品名称或片段"},
            "need_qty": {"type": "integer", "description": "顾客需要的数量，默认 1"}},
            "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "calc_price",
        "description": "计算应付金额（含满 300 减 50、会员 9 折、单笔优惠上限 100 元）。"
                       "所有报价必须使用本工具的结果，禁止自行计算。",
        "parameters": {"type": "object", "properties": {
            "items": {"type": "array", "description": "购物明细",
                      "items": {"type": "object", "properties": {
                          "name": {"type": "string", "description": "商品名"},
                          "qty": {"type": "integer", "description": "数量"}},
                          "required": ["name"]}},
            "member": {"type": "boolean", "description": "是否会员，默认 false"}},
            "required": ["items"]}}},
    {"type": "function", "function": {
        "name": "recommend_combo",
        "description": "按年龄段、预算、兴趣推荐最多 2 个商品组合（单件或礼盒），返回参考总价。",
        "parameters": {"type": "object", "properties": {
            "age_group": {"type": "string", "description": "孩子年龄，如：4 或 4岁"},
            "budget": {"type": "number", "description": "预算上限（元）"},
            "interest": {"type": "string", "description": "兴趣关键词，如：动物；可为空"}},
            "required": ["age_group", "budget"]}}},
    {"type": "function", "function": {
        "name": "add_to_cart",
        "description": "把商品加入会话购物车，校验库存后返回购物车摘要。",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "description": "商品名称或片段"},
            "qty": {"type": "integer", "description": "数量，默认 1"}},
            "required": ["name"]}}},
    {"type": "function", "function": {
        "name": "clear_cart",
        "description": "清空会话购物车。",
        "parameters": {"type": "object", "properties": {}, "required": []}}},
    {"type": "function", "function": {
        "name": "create_order",
        "description": "按购物车当前内容创建订单（高危动作，程序侧有确认闸门）。"
                       "顾客未明确说确认时，闸门会返回待确认状态与订单摘要。",
        "parameters": {"type": "object", "properties": {
            "member": {"type": "boolean", "description": "是否会员，缺省时读取顾客长期记忆"}},
            "required": []}}},
    {"type": "function", "function": {
        "name": "retrieve_kb",
        "description": "检索门店知识库（促销细则、活动规则、退换货政策、会员制度）。"
                       "回答政策类问题前必须先检索，只依据返回片段作答。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "检索问题，如：退换货要几天"},
            "top_k": {"type": "integer", "description": "返回片段数，默认 3"}},
            "required": ["query"]}}},
]

TOOL_NAMES = [t["function"]["name"] for t in TOOLS_SPEC]

# 知识问答 Agent 只允许用检索工具（职责隔离，避免它去动购物车）
KB_TOOL_NAMES = ["retrieve_kb"]


@dataclass
class ToolContext:
    """工具执行上下文（由图节点注入）。"""

    user_id: str
    session_id: str = ""
    last_user_text: str = ""
    prefs: dict = field(default_factory=dict)
    # 本轮已执行的工具记录（用于"不得擅自改数量重试"这类跨调用约束）
    records: list[dict] = field(default_factory=list)


@dataclass
class ToolOutcome:
    """工具执行结果。

    Attributes:
        result: 回填给模型的 JSON 数据。
        program_reply: 程序侧确定性话术（闸门/纠偏场景），非空时直接对外返回。
        gate: 闸门走向（仅 create_order）。
    """

    result: dict
    program_reply: str | None = None
    gate: str | None = None


def _member_of(args: dict, ctx: ToolContext) -> bool:
    """会员身份：工具参数优先，缺省读长期记忆。"""
    if "member" in args and args["member"] is not None:
        return bool(args["member"])
    return bool(ctx.prefs.get("is_member", False))


# 顾客原话里的数量（"3 套""100 件""2 个"）
QTY_RE = re.compile(r"(\d+)\s*(?:套|件|个|盒|只|台|辆|张)")


def _requested_qty(text: str) -> int | None:
    """从顾客原话里提取明确要求的数量。

    只有整句话里出现【唯一】一个数量时才生效：像"2 套积木和 1 个画板"
    这种多数量句子无法用一条规则约束，交回给模型与顾客确认。

    Args:
        text: 顾客消息原文。

    Returns:
        int | None: 顾客要求的数量；无法判断时返回 None。
    """
    found = QTY_RE.findall(text or "")
    if len(found) != 1:
        return None
    try:
        return int(found[0])
    except (TypeError, ValueError):
        return None


def _create_order(db: Session, args: dict, ctx: ToolContext) -> ToolOutcome:
    """create_order 的确认闸门实现（安全设计的核心落点）。"""
    decision = gate.judge(ctx.last_user_text)
    member = _member_of(args, ctx)

    if decision == gate.DECLINED:
        return ToolOutcome(
            result={"status": "declined", "cart": cart_domain.cart_summary(db, ctx.user_id)},
            program_reply="好的，购物车我先帮您留着，想好了随时跟我说确认下单就行。",
            gate=gate.DECLINED,
        )

    if decision == gate.EXECUTED:
        cart = cart_domain.cart_summary(db, ctx.user_id)
        if not cart:
            return ToolOutcome(
                result={"error": "购物车为空，无法下单"},
                program_reply="您的购物车是空的，先挑点喜欢的吧。",
                gate=gate.EXECUTED,
            )
        order = orders.place_order(db, ctx.user_id, member=member, session_id=ctx.session_id)
        if "error" in order:
            return ToolOutcome(
                result=order,
                program_reply=f"下单失败：{order['error']}",
                gate=gate.EXECUTED,
            )
        return ToolOutcome(
            result={"status": "created", "order": order},
            program_reply=(
                f"订单已创建。订单号 {order['order_no']}，"
                f"应付 {order['amounts']['final_total']} 元，感谢惠顾星橙玩具！"
            ),
            gate=gate.EXECUTED,
        )

    # 走向 3：未确认 -> 生成摘要请顾客确认（不产生任何订单）
    cart = cart_domain.cart_summary(db, ctx.user_id)
    if not cart:
        return ToolOutcome(
            result={"error": "购物车为空，无法下单"},
            program_reply="您的购物车是空的，先挑点喜欢的吧。",
            gate=gate.NEED_CONFIRMATION,
        )
    amounts = calc_price(db, cart_domain.cart_pricing_items(db, ctx.user_id), member=member)
    if "error" in amounts:
        return ToolOutcome(
            result=amounts,
            program_reply=f"暂时无法生成订单摘要：{amounts['error']}",
            gate=gate.NEED_CONFIRMATION,
        )
    summary = {
        "status": "need_confirmation",
        "customer_type": "会员" if member else "非会员",
        "cart": cart,
        "final_total": amounts["final_total"],
    }
    lines = "、".join(f"{row['name']}x{row['qty']}" for row in cart)
    return ToolOutcome(
        result=summary,
        program_reply=(
            f"帮您确认一下订单：{lines}，应付 {amounts['final_total']} 元。"
            '确认无误请回复"确认下单"。'
        ),
        gate=gate.NEED_CONFIRMATION,
    )


def dispatch(db: Session, ctx: ToolContext, name: str, args: dict) -> ToolOutcome:
    """执行一个工具调用（白名单内的注册名）。

    Args:
        db: 数据库会话。
        ctx: 执行上下文。
        name: 工具名。
        args: 模型给出的参数。

    Returns:
        ToolOutcome: 执行结果与可能的程序侧话术。
    """
    if name == "create_order":
        return _create_order(db, args, ctx)

    if name == "add_to_cart":
        # 数量以顾客原话为准：顾客明确说了数量，模型不得擅自改成别的数量
        requested = _requested_qty(ctx.last_user_text)
        try:
            wanted = int(args.get("qty", 1) or 1)
        except (TypeError, ValueError):
            wanted = 1
        if requested is not None and wanted != requested:
            return ToolOutcome(
                result={
                    "error": f"加购数量与顾客要求不一致（顾客要求 {requested}，你给的是 {wanted}）",
                    "hint": (
                        "数量以顾客原话为准，不得擅自更改。"
                        "如果库存不足，请先如实告知库存并询问顾客如何调整。"
                    ),
                }
            )
        # 本轮已有加购因库存不足被拒：禁止模型擅自减少数量重试，
        # 必须先如实告知顾客库存并询问如何调整（数量是顾客的决定权）
        for record in ctx.records:
            if record.get("tool") != "add_to_cart":
                continue
            error = (record.get("result") or {}).get("error")
            if isinstance(error, str) and "库存不足" in error:
                return ToolOutcome(
                    result={
                        "error": "本轮加购已因库存不足被拒绝",
                        "hint": (
                            "不得擅自减少数量重试。请如实告知顾客当前库存，"
                            "并询问是否按可用数量加购。"
                        ),
                    }
                )
        return ToolOutcome(
            result=cart_domain.add_to_cart(
                db, ctx.user_id, args.get("name", ""), args.get("qty", 1)
            )
        )
    if name == "clear_cart":
        return ToolOutcome(result=cart_domain.clear_cart(db, ctx.user_id))
    if name == "search_products":
        return ToolOutcome(result=catalog.search_products(db, **args))
    if name == "get_bestsellers":
        return ToolOutcome(
            result=catalog.get_bestsellers(
                db, args.get("category", ""), args.get("limit", 3)
            )
        )
    if name == "get_product_detail":
        return ToolOutcome(result=catalog.get_product_detail(db, args.get("name", "")))
    if name == "check_inventory":
        return ToolOutcome(
            result=catalog.check_inventory(
                db, args.get("name", ""), args.get("need_qty", 1)
            )
        )
    if name == "calc_price":
        return ToolOutcome(
            result=calc_price(db, args.get("items", []), member=_member_of(args, ctx))
        )
    if name == "recommend_combo":
        return ToolOutcome(
            result=catalog.recommend_combo(
                db, args.get("age_group", ""), args.get("budget", 0),
                args.get("interest", ""),
            )
        )
    if name == "retrieve_kb":
        # 延迟导入：RAG 依赖向量库，单元测试可替换
        from app.rag.search import retrieve

        return ToolOutcome(
            result=retrieve(db, args.get("query", ""), int(args.get("top_k", 3) or 3))
        )

    return ToolOutcome(
        result={
            "error": f"未知工具：{name}",
            "hint": f"只能调用以下工具：{', '.join(TOOL_NAMES)}",
        }
    )


def outcome_to_json(outcome: ToolOutcome) -> str:
    """把工具结果序列化成回填给模型的 JSON 字符串。"""
    return json.dumps(outcome.result, ensure_ascii=False, default=str)
