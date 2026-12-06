"""商品目录测试：三级匹配、检索、库存、推荐确定性。"""

from app.domain.catalog import (
    check_inventory,
    get_product_detail,
    parse_age,
    recommend_combo,
    search_products,
)
from app.domain.pricing import find_product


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
