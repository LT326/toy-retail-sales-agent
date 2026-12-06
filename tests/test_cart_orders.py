"""购物车与订单测试：库存联动、金额同源、取消回滚。"""

from app.domain import cart as cart_domain
from app.domain import orders
from app.domain.pricing import find_product


def test_add_to_cart_and_summary(db):
    result = cart_domain.add_to_cart(db, "u1", "恐龙乐园", 2)
    assert result["ok"] is True
    assert result["cart"][0]["qty"] == 2
    assert cart_domain.cart_summary(db, "u1")[0]["unit_price"] == 169.0


def test_add_to_cart_rejects_over_stock(db):
    result = cart_domain.add_to_cart(db, "u1", "恐龙乐园", 100)
    assert "error" in result
    assert "库存不足" in result["error"]
    assert cart_domain.cart_summary(db, "u1") == []


def test_add_to_cart_accumulates_and_checks_total(db):
    cart_domain.add_to_cart(db, "u1", "恐龙乐园", 20)
    result = cart_domain.add_to_cart(db, "u1", "恐龙乐园", 10)
    assert "error" in result  # 20 + 10 > 25


def test_clear_cart(db):
    cart_domain.add_to_cart(db, "u1", "恐龙乐园", 2)
    result = cart_domain.clear_cart(db, "u1")
    assert result["cleared"] == 2
    assert cart_domain.cart_summary(db, "u1") == []


def test_place_order_deducts_stock_and_clears_cart(db):
    cart_domain.add_to_cart(db, "u1", "恐龙乐园", 1)
    order = orders.place_order(db, "u1", member=True, session_id="s1")
    assert order["order_no"].startswith("SO-")
    assert order["amounts"]["final_total"] == 152.1  # 169 x 0.9
    assert order["status"] == "已创建"
    assert find_product(db, "恐龙乐园").stock == 24
    assert cart_domain.cart_summary(db, "u1") == []


def test_place_order_empty_cart(db):
    assert "error" in orders.place_order(db, "u_empty", member=False)


def test_cancel_order_restores_stock(db):
    cart_domain.add_to_cart(db, "u1", "恐龙乐园", 2)
    order = orders.place_order(db, "u1", member=False, session_id="s1")
    assert find_product(db, "恐龙乐园").stock == 23

    result = orders.cancel_order(db, order["order_no"])
    assert result["ok"] is True
    assert result["status"] == "已取消"
    assert find_product(db, "恐龙乐园").stock == 25

    again = orders.cancel_order(db, order["order_no"])
    assert "error" in again


def test_order_no_increments(db):
    cart_domain.add_to_cart(db, "u1", "抱抱熊毛绒公仔", 1)
    first = orders.place_order(db, "u1", member=False)
    cart_domain.add_to_cart(db, "u1", "抱抱熊毛绒公仔", 1)
    second = orders.place_order(db, "u1", member=False)
    assert first["order_no"] != second["order_no"]


def test_list_and_get_order(db):
    cart_domain.add_to_cart(db, "u1", "抱抱熊毛绒公仔", 1)
    created = orders.place_order(db, "u1", member=False, session_id="s1")
    rows = orders.list_orders(db, user_id="u1")
    assert len(rows) == 1
    assert orders.get_order(db, created["order_no"])["order_no"] == created["order_no"]
    assert "error" in orders.get_order(db, "SO-不存在")
