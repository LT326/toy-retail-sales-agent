"""价格计算：全系统唯一的计价入口（价格纪律的落点）。

设计要点（对应设计文档 5.5 / 7.2）：
1. 只有这一个函数能算出金额，Agent 的报价、订单金额、确认摘要全部调用它，
   因此"报价一个数、扣款另一个数"在结构上不可能发生；
2. 促销规则从 promotion_rules 表读取（运营改规则不用改代码），
   表里缺规则时回落到文档约定的默认值，保证系统可启动；
3. 优惠封顶是代码级防线，不依赖提示词。
"""

from sqlalchemy.orm import Session

from app.models import Product, PromotionRule

# 规则缺失时的回落默认值（与需求文档术语表一致）
DEFAULT_RULES = {
    "MEMBER_DISCOUNT": 0.9,           # 会员 9 折
    "FULL_REDUCTION_THRESHOLD": 300,  # 满 300
    "FULL_REDUCTION_OFF": 50,         # 减 50
    "DISCOUNT_CAP": 100.0,            # 单笔优惠上限 100 元
}

# 金额字段白名单：计价审计 Agent 用它判断"回答里出现的金额是否来自工具"
MONEY_KEYS = (
    "price",
    "unit_price",
    "line_total",
    "subtotal",
    "full_reduction",
    "member_discount",
    "total_discount",
    "final_total",
    "total_ref",
)


def load_rules(db: Session) -> dict:
    """读取生效中的促销规则，缺失项回落默认值。

    Args:
        db: 数据库会话。

    Returns:
        dict: {规则 code: 数值}。
    """
    rules = dict(DEFAULT_RULES)
    for row in db.query(PromotionRule).filter(PromotionRule.active.is_(True)).all():
        rules[row.code] = float(row.value)
    return rules


def find_product(db: Session, name: str) -> Product | None:
    """按名称/编号查找商品：精确 -> 子串 -> 关键词打分 三级匹配。

    前两级与第 11 章一致；第三级刻意改成"打分取最优"而不是"先到先得"：
    实测发现数据库返回顺序不保证按 id，"恐龙乐园积木"会先撞上
    关键词里同样含"积木"的"星橙积木·城市消防局"，把商品认错。
    打分口径：命中关键词个数 x10 + 名称里也出现该关键词 +5，同分按 id 稳定排序。

    Args:
        db: 数据库会话。
        name: 商品名称、编号或名称片段。

    Returns:
        Product | None: 命中的商品；找不到返回 None。
    """
    if not name:
        return None
    key = str(name).strip()
    if not key:
        return None
    products = db.query(Product).order_by(Product.id).all()
    for p in products:
        if p.name == key or p.id.upper() == key.upper():
            return p
    for p in products:
        if key in p.name:
            return p
    best: Product | None = None
    best_score = 0
    for p in products:
        keywords = [k for k in (p.keywords or []) if k]
        hits = sum(1 for k in keywords if k in key)
        name_hit = any(k in p.name for k in keywords if k in key)
        score = hits * 10 + (5 if name_hit else 0)
        if score > best_score:
            best, best_score = p, score
    return best


def calc_price(db: Session, items: list, member: bool = False) -> dict:
    """计算应付金额：小计 -> 满减 -> 会员折 -> 优惠封顶。

    计算顺序与门店 POS 一致：
        1) subtotal      = 各行小计求和；
        2) 满减          = subtotal >= 门槛 时减固定金额；
        3) 会员折扣      = (subtotal - 满减) * (1 - 会员折扣率)；
        4) 优惠封顶      = 总优惠超过上限时截断，并标记 discount_capped。

    Args:
        db: 数据库会话。
        items: [{"name": 商品名或片段, "qty": 数量}, ...]。
        member: 是否会员。

    Returns:
        dict: 明细行 + subtotal / full_reduction / member_discount /
              total_discount / discount_capped / final_total；
              任一商品不存在或数量非法时返回 {"error": ...}。
    """
    if not items:
        return {"error": "购物明细为空，无法计价"}

    rules = load_rules(db)
    threshold = rules["FULL_REDUCTION_THRESHOLD"]
    off = rules["FULL_REDUCTION_OFF"]
    member_rate = rules["MEMBER_DISCOUNT"]
    cap = rules["DISCOUNT_CAP"]

    lines: list[dict] = []
    subtotal = 0.0
    for it in items:
        name = str(it.get("name", "")).strip()
        try:
            qty = int(it.get("qty", 1))
        except (TypeError, ValueError):
            return {"error": f"商品 {name} 数量非法：{it.get('qty')}"}
        if qty < 1:
            return {"error": f"商品 {name} 数量非法：{qty}"}
        product = find_product(db, name)
        if product is None:
            return {"error": f"未找到商品：{name}", "hint": "请确认商品名称"}
        line_total = round(product.price * qty, 2)
        subtotal += line_total
        lines.append(
            {
                "name": product.name,
                "qty": qty,
                "unit_price": product.price,
                "line_total": line_total,
            }
        )
    subtotal = round(subtotal, 2)

    full_reduction = off if subtotal >= threshold else 0
    member_discount = (
        round((subtotal - full_reduction) * (1 - member_rate), 2) if member else 0.0
    )
    total_discount = round(full_reduction + member_discount, 2)
    capped = False
    if total_discount > cap:
        total_discount = cap
        capped = True
    final_total = round(subtotal - total_discount, 2)

    return {
        "lines": lines,
        "member": bool(member),
        "subtotal": subtotal,
        "full_reduction": full_reduction,
        "member_discount": member_discount,
        "total_discount": total_discount,
        "discount_capped": capped,
        "final_total": final_total,
    }
