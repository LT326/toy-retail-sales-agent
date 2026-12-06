"""商品目录能力：检索、详情、库存、组合推荐。

与第 11 章 domain.py 的算法口径保持一致（同样的三级匹配、同样的推荐打分），
区别只是数据源从内存列表换成了 PostgreSQL。
"""

import re

from sqlalchemy.orm import Session

from app.domain.pricing import find_product
from app.models import Product

# 检索结果上限：防止工具返回撑爆上下文（设计文档工具表的失效模式应对）
MAX_SEARCH_RESULTS = 8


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
    }


def search_products(
    db: Session, keyword: str = "", age_group: str = "", max_price=None
) -> dict:
    """多条件商品检索：关键词 + 适用年龄 + 价格上限。

    Args:
        db: 数据库会话。
        keyword: 关键词，匹配商品名/品类/关键词，可为空。
        age_group: 目标年龄，可为空表示不限。
        max_price: 价格上限（元），None 表示不限。

    Returns:
        dict: {"count": 命中数, "products": [摘要, ...]}，最多 8 条。
    """
    age = parse_age(age_group)
    results: list[dict] = []
    for p in db.query(Product).order_by(Product.id).all():
        if keyword:
            hay = p.name + p.category + "".join(p.keywords or [])
            if keyword not in hay:
                continue
        if age is not None and not (p.age_min <= age <= p.age_max):
            continue
        if max_price is not None and p.price > float(max_price):
            continue
        results.append(_brief(p))
    return {"count": len(results), "products": results[:MAX_SEARCH_RESULTS]}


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
