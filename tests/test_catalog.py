"""商品目录测试：三级匹配、检索、库存、推荐确定性、热销查询。"""

from app.domain.catalog import (
    check_inventory,
    get_bestsellers,
    get_product_detail,
    parse_age,
    recommend_combo,
    search_products,
)
from app.domain.pricing import find_product
from scripts.seed import PRODUCTS


def test_find_product_three_levels(db):
    """精确 -> 子串 -> 关键词打分 三级匹配。"""
    assert find_product(db, "星橙积木·恐龙乐园").id == "P001"
    assert find_product(db, "P001").name == "星橙积木·恐龙乐园"
    assert find_product(db, "恐龙乐园").id == "P001"  # 子串
    assert find_product(db, "恐龙").id == "P001"  # 关键词
    assert find_product(db, "不存在的商品") is None


def test_find_product_keyword_scoring_beats_first_match(db):
    """回归：'恐龙乐园积木' 不能因为同样含'积木'就落到消防局。

    这是实测缺陷：数据库返回顺序不保证按 id，先到先得会认错商品。
    """
    assert find_product(db, "恐龙乐园积木").id == "P001"
    assert find_product(db, "太空空间站积木").id == "P002"
    assert find_product(db, "城市消防局积木").id == "P003"


def test_search_products(db):
    result = search_products(db, keyword="恐龙")
    assert result["count"] == 1
    assert result["products"][0]["name"] == "星橙积木·恐龙乐园"

    by_age = search_products(db, age_group="4")
    assert all(p["age"].startswith("4-") or "-" in p["age"] for p in by_age["products"])
    assert by_age["count"] >= 1

    cheap = search_products(db, max_price=60)
    assert all(p["price"] <= 60 for p in cheap["products"])


def test_get_product_detail(db):
    detail = get_product_detail(db, "恐龙乐园")
    assert detail["price"] == 169.0
    assert detail["stock"] == 25
    assert "age" in detail
    assert "error" in get_product_detail(db, "查无此物")


def test_check_inventory(db):
    ok = check_inventory(db, "恐龙乐园", 1)
    assert ok["enough"] is True
    assert ok["stock"] == 25
    short = check_inventory(db, "恐龙乐园", 100)
    assert short["enough"] is False
    assert "error" in check_inventory(db, "查无此物")


def test_recommend_combo_deterministic(db):
    """同输入必须给出同一结果（演示可复现）。"""
    first = recommend_combo(db, "4", 200, "动物")
    second = recommend_combo(db, "4岁", 200, "动物")
    assert first["combos"] == second["combos"]
    assert len(first["combos"]) <= 2
    for combo in first["combos"]:
        assert combo["total_ref"] <= 200
        assert "calc_price" in combo["note"]


def test_recommend_combo_errors(db):
    assert "error" in recommend_combo(db, "没有年龄", 200)
    assert "error" in recommend_combo(db, "4", "不是数字")


def test_parse_age():
    assert parse_age("4") == 4
    assert parse_age("4岁") == 4
    assert parse_age("3-6") == 3
    assert parse_age(7) == 7
    assert parse_age("abc") is None


# ---------------------------------------------------------------------------
# 泛词映射与放宽兜底（回归：曾经把"礼物"当关键词硬搜，搜不到就结束对话）
# ---------------------------------------------------------------------------
def test_search_products_generic_gift_maps_to_tag(db):
    """「礼物」是泛词：按标签/品类过滤，不做关键词硬匹配。"""
    result = search_products(db, keyword="礼物")
    assert result["relaxed"] is False
    assert result["count"] >= 3
    for product in result["products"]:
        assert product["sales_count"] >= 0


def test_search_products_generic_word_not_filtered(db):
    """「玩具」「最火」这类词不携带商品信息，不做过滤。"""
    toys = search_products(db, keyword="玩具")
    assert toys["relaxed"] is False
    assert toys["count"] == len(PRODUCTS)


def test_search_products_relaxed_fallback(db):
    """真搜不到才放宽为在售商品，并标记 relaxed 供模型如实说明。"""
    result = search_products(db, keyword="量子计算机")
    assert result["relaxed"] is True
    assert result["count"] >= 1
    assert result["note"]
    # 放宽后仍按销量降序
    sales = [p["sales_count"] for p in result["products"]]
    assert sales == sorted(sales, reverse=True)


def test_search_products_sorted_by_sales(db):
    """检索结果按销量降序，命中多件时优先给热销款。"""
    result = search_products(db, keyword="积木")
    sales = [p["sales_count"] for p in result["products"]]
    assert sales == sorted(sales, reverse=True)


# ---------------------------------------------------------------------------
# 热销查询
# ---------------------------------------------------------------------------
def test_get_bestsellers_global(db):
    top = get_bestsellers(db)
    assert top["relaxed"] is False
    assert top["count"] == 3
    first = top["products"][0]
    assert first["name"] == "星橙礼盒·生日惊喜套装"
    assert first["sales_count"] == 4860
    # 严格按销量降序
    sales = [p["sales_count"] for p in top["products"]]
    assert sales == sorted(sales, reverse=True)


def test_get_bestsellers_by_category(db):
    gift = get_bestsellers(db, category="礼物", limit=5)
    assert gift["relaxed"] is False
    assert gift["count"] == 5
    assert gift["products"][0]["name"] == "星橙礼盒·生日惊喜套装"
    # 分类过滤后仍按销量降序
    sales = [p["sales_count"] for p in gift["products"]]
    assert sales == sorted(sales, reverse=True)


def test_get_bestsellers_unknown_category_relaxes(db):
    """分类没有匹配商品时放宽为全场热销，并要求模型如实说明。"""
    result = get_bestsellers(db, category="量子计算机")
    assert result["relaxed"] is True
    assert result["note"]
    assert result["products"][0]["name"] == "星橙礼盒·生日惊喜套装"


def test_get_bestsellers_limit_clamped(db):
    assert get_bestsellers(db, limit=0)["count"] == 1
    assert get_bestsellers(db, limit=99)["count"] == 8
    assert get_bestsellers(db, limit="不是数字")["count"] == 3


# ---------------------------------------------------------------------------
# 种子数据口径（保护既有验收断言）
# ---------------------------------------------------------------------------
def test_seed_sales_long_tail_with_unique_top1():
    """销量互不相同、呈长尾分布，Top1 明确且唯一。"""
    sales = [item["sales_count"] for item in PRODUCTS]
    assert len(set(sales)) == len(sales)
    assert max(sales) >= 4000
    assert min(sales) <= 300
    top1 = max(PRODUCTS, key=lambda item: item["sales_count"])
    assert top1["id"] == "P014"
    assert sum(1 for value in sales if value == top1["sales_count"]) == 1


def test_seed_keeps_dinosaur_unique():
    """除 P001 外不得出现"恐龙"，否则检索唯一性断言会被打破。"""
    for item in PRODUCTS:
        if item["id"] == "P001":
            continue
        hay = item["name"] + item["category"] + "".join(item["keywords"])
        assert "恐龙" not in hay


def test_recommend_combo_keeps_t01_baseline(db):
    """回归：T-01 依赖 4 岁 / 200 元 / 动物 推荐的仍是小火车 + 恐龙乐园。

    新增商品若同时满足「年龄段覆盖 4 岁」「价格 <= 200」「关键词含动物」，
    会挤掉这两件，导致会员价 286.2 的断言失效。
    """
    combos = recommend_combo(db, "4", 200, "动物")["combos"]
    assert [c["items"] for c in combos] == [
        ["电动小火车轨道套装"],
        ["星橙积木·恐龙乐园"],
    ]
