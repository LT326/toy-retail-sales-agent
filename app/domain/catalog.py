"""商品目录能力：检索、详情、库存、组合推荐、热销查询。

与第 11 章 domain.py 的算法口径保持一致（同样的三级匹配、同样的推荐打分），
区别只是数据源从内存列表换成了 PostgreSQL，并补了两件第 11 章没有的能力：

1. 泛词映射：顾客说"礼物""玩具""最火"这类词时不做关键词硬匹配，
   "礼物"按标签/品类过滤，"玩具/最火"这类不携带商品信息的词直接不过滤；
2. 放宽兜底：关键词真搜不到时放宽为在售商品（并标记 relaxed），
   避免回一句"暂未检索到含 XX 关键词的商品"就结束。
"""

import re

from sqlalchemy.orm import Session

from app.domain.pricing import find_product
from app.models import Product

# 检索结果上限：防止工具返回撑爆上下文（设计文档工具表的失效模式应对）
MAX_SEARCH_RESULTS = 8

# 热销查询默认返回条数
DEFAULT_BESTSELLERS = 3

# 泛词 -> 标签：这类词不是商品名，改为按标签/品类过滤
GENERIC_TAG_ALIASES = {
    "礼物": "礼物",
    "礼品": "礼物",
    "礼盒": "礼物",
    "生日礼物": "礼物",
    "节日礼物": "礼物",
    "送人": "礼物",
}

# 泛词 -> 不做关键词过滤：词本身不携带商品信息（"最火/热门"应走 get_bestsellers）
GENERIC_NO_FILTER = frozenset(
    {
        "玩具", "东西", "商品", "推荐", "热门", "最火", "爆款",
        "畅销", "销量", "有什么", "卖什么", "哪些",
    }
)


def parse_age(text) -> int | None:
    """从 "4"、"4岁"、"3-6" 等文本中提取一个整数年龄（取第一个数字）。

    Args:
        text: 任意包含年龄的文本。

    Returns:
        int | None: 年龄；无法解析返回 None。
    """
    if text is None:
        return None
    if isinstance(text, (int, float)):
        return int(text)
    m = re.search(r"\d{1,2}", str(text))
    return int(m.group()) if m else None


def _brief(p: Product) -> dict:
    """商品摘要（列表场景用，省略描述与关键词）。"""
    return {
        "name": p.name,
        "category": p.category,
        "age": f"{p.age_min}-{p.age_max}岁",
        "price": p.price,
        "stock": p.stock,
        "sales_count": p.sales_count,
    }


def _match_keyword(p: Product, keyword: str) -> bool:
    """关键词匹配：名称、品类、标签任一包含即可。"""
    hay = p.name + p.category + "".join(p.keywords or [])
    return keyword in hay


def _match_tag(p: Product, tag: str) -> bool:
    """标签/品类匹配：标签命中、品类相等或名称包含都算命中。"""
    return tag in (p.keywords or []) or p.category == tag or tag in p.name


def _sales_order(rows: list[Product]) -> list[Product]:
    """按销量降序、同销量按 id 升序，保证结果稳定可复现。"""
    return sorted(rows, key=lambda p: (-p.sales_count, p.id))


def search_products(
    db: Session, keyword: str = "", age_group: str = "", max_price=None
) -> dict:
    """多条件商品检索：关键词 + 适用年龄 + 价格上限。

    Args:
        db: 数据库会话。
        keyword: 关键词，匹配商品名/品类/标签；泛词会被映射或忽略，可为空。
        age_group: 目标年龄，可为空表示不限。
        max_price: 价格上限（元），None 表示不限。

    Returns:
        dict: {"count": 命中数, "products": [摘要, ...]}，最多 8 条，按销量降序；
              关键词没命中而放宽时 relaxed=True 且带 note，模型必须如实说明。
    """
    age = parse_age(age_group)
    raw_keyword = (keyword or "").strip()
    tag = GENERIC_TAG_ALIASES.get(raw_keyword)
    if tag:
        matcher = lambda p: _match_tag(p, tag)  # noqa: E731
        applied = tag
    elif raw_keyword in GENERIC_NO_FILTER:
        matcher = None
        applied = ""
    elif raw_keyword:
        matcher = lambda p: _match_keyword(p, raw_keyword)  # noqa: E731
        applied = raw_keyword
    else:
        matcher = None
        applied = ""

    all_rows = db.query(Product).order_by(Product.id).all()

    def collect(use_keyword: bool) -> list[Product]:
        rows: list[Product] = []
        for p in all_rows:
            if use_keyword and matcher is not None and not matcher(p):
                continue
            if age is not None and not (p.age_min <= age <= p.age_max):
                continue
            if max_price is not None and p.price > float(max_price):
                continue
            rows.append(p)
        return rows

    rows = collect(True)
    relaxed = False
    note = ""
    if not rows and applied:
        # 关键词没命中：放宽关键词，保留年龄与价格条件
        rows = collect(False)
        relaxed = True
        note = (
            f"没有找到与「{raw_keyword}」直接匹配的商品，"
            "以下是符合条件的在售商品（按销量降序），请如实说明这一点。"
        )
    if not rows:
        # 年龄或价格条件也太严：退回全场在售商品
        rows = [p for p in all_rows if p.stock > 0]
        relaxed = True
        note = "没有满足年龄或价格条件的商品，以下是门店在售商品（按销量降序）。"

    ordered = _sales_order(rows)
    return {
        "count": len(ordered),
        "products": [_brief(p) for p in ordered[:MAX_SEARCH_RESULTS]],
        "keyword": raw_keyword,
        "relaxed": relaxed,
        "note": note,
    }


def get_bestsellers(
    db: Session, category: str = "", limit: int = DEFAULT_BESTSELLERS
) -> dict:
    """按销量降序返回热销商品（可按分类或标签过滤）。

    顾客问"最火/热门/爆款/销量最好"时必须走这里：销量是真实字段，
    不允许模型凭印象编造。

    Args:
        db: 数据库会话。
        category: 分类或标签（如 礼物、积木、毛绒）；为空表示全场。
        limit: 返回条数，默认 3，最大 8。

    Returns:
        dict: {"count", "category", "relaxed", "note", "products"}；
              分类/标签没有匹配商品时放宽为全场热销并标记 relaxed。
    """
    word = (category or "").strip()
    tag = GENERIC_TAG_ALIASES.get(word, word)
    try:
        top = int(limit)
    except (TypeError, ValueError):
        top = DEFAULT_BESTSELLERS
    top = max(1, min(top, MAX_SEARCH_RESULTS))

    all_rows = db.query(Product).order_by(Product.id).all()
    rows = [p for p in all_rows if not tag or _match_tag(p, tag)]
    relaxed = False
    note = ""
    if not rows:
        rows = list(all_rows)
        relaxed = True
        note = (
            f"没有找到「{word}」相关的商品，以下是全场热销商品（按销量降序），"
            "请如实说明这一点，不要把它说成该分类的热销。"
        )

    ordered = _sales_order(rows)[:top]
    return {
        "count": len(ordered),
        "category": word,
        "relaxed": relaxed,
        "note": note,
        "products": [_brief(p) for p in ordered],
    }


def get_product_detail(db: Session, name: str) -> dict:
    """查询单个商品的完整信息。

    Args:
        db: 数据库会话。
        name: 商品名称或片段。

    Returns:
        dict: 商品完整字段；找不到时返回 {"error", "hint"}。
    """
    p = find_product(db, name)
    if p is None:
        return {"error": f"未找到商品：{name}", "hint": "可先用 search_products 检索"}
    return {
        "id": p.id,
        "name": p.name,
        "category": p.category,
        "age": f"{p.age_min}-{p.age_max}岁",
        "age_min": p.age_min,
        "age_max": p.age_max,
        "price": p.price,
        "stock": p.stock,
        "sales_count": p.sales_count,
        "keywords": p.keywords or [],
        "desc": p.description,
    }


def check_inventory(db: Session, name: str, need_qty: int = 1) -> dict:
    """查询库存并判断是否满足需求量（enough 由程序算，不让模型自己比大小）。

    Args:
        db: 数据库会话。
        name: 商品名称或片段。
        need_qty: 需求数量，默认 1。

    Returns:
        dict: {"product", "stock", "need_qty", "enough"}；未找到含 error。
    """
    p = find_product(db, name)
    if p is None:
        return {"error": f"未找到商品：{name}"}
    try:
        need = int(need_qty) if need_qty else 1
    except (TypeError, ValueError):
        need = 1
    return {
        "product": p.name,
        "stock": p.stock,
        "need_qty": need,
        "enough": p.stock >= need,
    }


def recommend_combo(
    db: Session, age_group: str, budget: float, interest: str = ""
) -> dict:
    """按年龄 + 预算 + 兴趣推荐最多 2 个组合（确定性算法，结果可复现）。

    打分 = 兴趣命中数 * 100 + 组合总价：命中兴趣的方案优先，
    同等命中时优先总价更接近预算的方案。候选为"单件"与"两件组合（总价不超预算）"。

    Args:
        db: 数据库会话。
        age_group: 目标年龄。
        budget: 预算上限（元）。
        interest: 兴趣关键词，可为空。

    Returns:
        dict: {"age", "budget", "interest", "combos": [...]}；
              年龄或预算无法解析时返回 {"error": ...}。
    """
    age = parse_age(age_group)
    if age is None:
        return {"error": "无法解析年龄，请向顾客确认孩子几岁"}
    try:
        budget = float(budget)
    except (TypeError, ValueError):
        return {"error": f"预算无法解析：{budget}"}

    def hits(p: Product) -> int:
        if not interest:
            return 0
        hay = "".join(p.keywords or []) + p.category + p.name
        return 1 if interest in hay else 0

    cands = [
        p
        for p in db.query(Product).order_by(Product.id).all()
        if p.age_min <= age <= p.age_max and p.price <= budget
    ]
    scored: list[tuple[float, list[str], float]] = []
    for p in cands:
        scored.append((hits(p) * 100 + p.price, [p.name], p.price))
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            total = cands[i].price + cands[j].price
            if total <= budget:
                s = (hits(cands[i]) + hits(cands[j])) * 100 + total
                scored.append((s, [cands[i].name, cands[j].name], total))
    # 分数降序、同分按商品名稳定排序，保证演示可复现
    scored.sort(key=lambda x: (-x[0], x[1]))
    combos = [
        {
            "items": names,
            "total_ref": total,
            "note": "参考总价；最终应付金额（含优惠）请调用 calc_price",
        }
        for _, names, total in scored[:2]
    ]
    return {"age": age, "budget": budget, "interest": interest, "combos": combos}
