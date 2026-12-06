"""计价口径测试：金额只能来自 calc_price，且与第 11 章文档数值一致。"""

from app.domain.pricing import calc_price, load_rules
from app.models import PromotionRule


def test_member_price_368(db):
    """368 元（199+169）会员：满减 50 + 会员折 31.8 = 286.2。"""
    result = calc_price(
        db,
        [{"name": "电动小火车轨道套装", "qty": 1}, {"name": "恐龙乐园", "qty": 1}],
        member=True,
    )
    assert result["subtotal"] == 368.0
    assert result["full_reduction"] == 50
    assert result["member_discount"] == 31.8
    assert result["total_discount"] == 81.8
    assert result["final_total"] == 286.2
    assert result["discount_capped"] is False


def test_non_member_507(db):
    """507 元（169x3）非会员：满减 50 = 457。"""
    result = calc_price(db, [{"name": "恐龙乐园", "qty": 3}], member=False)
    assert result["subtotal"] == 507.0
    assert result["full_reduction"] == 50
    assert result["member_discount"] == 0.0
    assert result["final_total"] == 457.0


def test_discount_cap(db):
    """598 元会员：满减 50 + 会员折 54.8 = 104.8 > 100，封顶后应付 498。"""
    result = calc_price(
        db, [{"name": "星橙积木·太空空间站", "qty": 2}], member=True
    )
    assert result["subtotal"] == 598.0
    assert result["total_discount"] == 100.0
    assert result["discount_capped"] is True
    assert result["final_total"] == 498.0


def test_no_full_reduction_below_threshold(db):
    """未满 300 不满减。"""
    result = calc_price(db, [{"name": "抱抱熊毛绒公仔", "qty": 1}], member=True)
    assert result["full_reduction"] == 0
    assert result["final_total"] == 80.1


def test_empty_items(db):
    assert "error" in calc_price(db, [], member=False)


def test_unknown_product(db):
    result = calc_price(db, [{"name": "不存在的玩具", "qty": 1}])
    assert "error" in result


def test_invalid_qty(db):
    assert "error" in calc_price(db, [{"name": "恐龙乐园", "qty": 0}])
    assert "error" in calc_price(db, [{"name": "恐龙乐园", "qty": "abc"}])


def test_rules_come_from_database(db):
    """促销规则改表即生效（运营改规则不用改代码）。"""
    row = db.query(PromotionRule).filter(PromotionRule.code == "FULL_REDUCTION_OFF").one()
    row.value = 80
    db.flush()
    rules = load_rules(db)
    assert rules["FULL_REDUCTION_OFF"] == 80
    result = calc_price(db, [{"name": "恐龙乐园", "qty": 3}], member=False)
    assert result["full_reduction"] == 80
    assert result["final_total"] == 427.0
