"""购物车：会话内业务状态的持久化版本。

与第 11 章内存 Cart 的差别：
1. 状态落库，进程重启/多 worker 都不丢；
2. 加购时校验"购物车已有 + 本次新增 <= 库存"，超库存明确拒绝；
3. 每次工具返回全量摘要，模型不需要（也不允许）自己记住购物车内容。

实现注意：明细行一律用显式查询而不是 ORM 关系对象 —— 同一会话里
删除/清空后关系集合可能是脏的，显式查询才能保证"看到的永远是库里最新状态"。
"""

from sqlalchemy.orm import Session

from app.domain.pricing import find_product
from app.models import Cart, CartItem


def get_open_cart(db: Session, user_id: str, create: bool = True) -> Cart | None:
    """取用户当前 open 状态的购物车；不存在且 create=True 时新建。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。
        create: 不存在时是否创建。

    Returns:
        Cart | None: 购物车对象。
    """
    cart = (
        db.query(Cart)
        .filter(Cart.user_id == user_id, Cart.status == "open")
        .order_by(Cart.id.desc())
        .first()
    )
    if cart is None and create:
        cart = Cart(user_id=user_id, status="open")
        db.add(cart)
        db.flush()
    return cart


def _items_of(db: Session, cart: Cart | None) -> list[CartItem]:
    """购物车明细行（显式查询，避免关系缓存过期）。"""
    if cart is None:
        return []
    return (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id)
        .order_by(CartItem.id)
        .all()
    )


def cart_items(db: Session, user_id: str) -> list[CartItem]:
    """取用户当前购物车的明细行（下单流程用）。"""
    return _items_of(db, get_open_cart(db, user_id, create=False))


def cart_summary(db: Session, user_id: str) -> list[dict]:
    """购物车摘要（含单价，供订单确认摘要使用）。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。

    Returns:
        list: [{"name", "qty", "unit_price"}, ...]。
    """
    cart = get_open_cart(db, user_id, create=False)
    return [
        {"name": item.product.name, "qty": item.qty, "unit_price": item.product.price}
        for item in _items_of(db, cart)
    ]


def cart_pricing_items(db: Session, user_id: str) -> list[dict]:
    """把购物车转成 calc_price 需要的入参形态。"""
    return [{"name": row["name"], "qty": row["qty"]} for row in cart_summary(db, user_id)]


def add_to_cart(db: Session, user_id: str, name: str, qty: int = 1) -> dict:
    """加入购物车（校验商品存在、数量合法、库存充足）。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。
        name: 商品名称或片段。
        qty: 数量，默认 1。

    Returns:
        dict: {"ok": True, "cart": 摘要} 或 {"error": ...}。
    """
    product = find_product(db, name)
    if product is None:
        return {"error": f"未找到商品：{name}"}
    try:
        qty = int(qty) if qty else 1
    except (TypeError, ValueError):
        return {"error": f"数量非法：{qty}"}
    if qty < 1:
        return {"error": f"数量非法：{qty}"}

    cart = get_open_cart(db, user_id)
    # create=True 时必定返回购物车；这里只是给类型检查一个收敛点
    assert cart is not None, "get_open_cart(create=True) 应始终返回购物车"
    item = (
        db.query(CartItem)
        .filter(CartItem.cart_id == cart.id, CartItem.product_id == product.id)
        .first()
    )
    current = item.qty if item else 0
    if current + qty > product.stock:
        return {
            "error": (
                f"库存不足：{product.name} 当前库存 {product.stock}，"
                f"购物车已有 {current}，无法再加 {qty}"
            )
        }
    if item is None:
        db.add(CartItem(cart_id=cart.id, product_id=product.id, qty=qty))
    else:
        item.qty = current + qty
    db.flush()
    return {"ok": True, "cart": cart_summary(db, user_id)}


def clear_cart(db: Session, user_id: str) -> dict:
    """清空购物车。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。

    Returns:
        dict: {"ok": True, "cleared": 被清掉的件数}。
    """
    cart = get_open_cart(db, user_id, create=False)
    items = _items_of(db, cart)
    cleared = sum(item.qty for item in items)
    for item in items:
        db.delete(item)
    db.flush()
    return {"ok": True, "cleared": cleared}
