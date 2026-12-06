"""订单：创建（扣库存 + 计价 + 清购物车）与取消（回滚库存）。

关键约束：订单金额必须来自 pricing.calc_price —— 与顾客看到的报价同源，
这是"价格幻觉率 0"在代码结构上的保证。
"""

import time

from sqlalchemy.orm import Session

from app.domain.cart import cart_items, cart_pricing_items, get_open_cart
from app.domain.pricing import calc_price
from app.models import Order, OrderItem


def next_order_no(db: Session) -> str:
    """生成订单号 SO-YYYYMMDD-NNN（当天序号递增，冲突时顺延）。

    Args:
        db: 数据库会话。

    Returns:
        str: 订单号。
    """
    day = time.strftime("%Y%m%d")
    prefix = f"SO-{day}-"
    count = db.query(Order).filter(Order.order_no.like(f"{prefix}%")).count()
    seq = count + 1
    while db.query(Order).filter(Order.order_no == f"{prefix}{seq:03d}").first():
        seq += 1
    return f"{prefix}{seq:03d}"


def order_to_dict(order: Order) -> dict:
    """把订单对象转成工具/接口返回用的字典。"""
    return {
        "order_no": order.order_no,
        "user_id": order.user_id,
        "member": order.member,
        "items": [
            {
                "name": it.product_name,
                "qty": it.qty,
                "unit_price": it.unit_price,
                "line_total": it.line_total,
            }
            for it in order.items
        ],
        "amounts": {
            "subtotal": order.subtotal,
            "full_reduction": order.full_reduction,
            "member_discount": order.member_discount,
            "total_discount": order.total_discount,
            "discount_capped": order.discount_capped,
            "final_total": order.final_total,
        },
        "status": order.status,
        "created_at": order.created_at.isoformat() if order.created_at else "",
    }


def place_order(
    db: Session, user_id: str, member: bool, session_id: str = ""
) -> dict:
    """按购物车当前内容创建订单：计价 -> 扣库存 -> 写订单 -> 关闭购物车。

    整个过程必须在同一个事务里（调用方用 session_scope 或请求级会话保证），
    否则会出现"扣了库存没写订单"的脏数据。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。
        member: 是否会员。
        session_id: 会话标识（审计用）。

    Returns:
        dict: 订单字典；购物车为空或计价失败时返回 {"error": ...}。
    """
    cart = get_open_cart(db, user_id, create=False)
    lines = cart_items(db, user_id)
    if not lines:
        return {"error": "购物车为空，无法下单"}

    items = cart_pricing_items(db, user_id)
    amounts = calc_price(db, items, member=member)
    if "error" in amounts:
        return amounts

    # 扣库存前再校验一次：加购到下单之间库存可能被别的会话买走
    for item in lines:
        if item.product.stock < item.qty:
            return {
                "error": (
                    f"库存不足：{item.product.name} 当前库存 {item.product.stock}，"
                    f"需要 {item.qty}"
                )
            }
    for item in lines:
        item.product.stock -= item.qty

    order = Order(
        order_no=next_order_no(db),
        user_id=user_id,
        session_id=session_id,
        member=bool(member),
        subtotal=amounts["subtotal"],
        full_reduction=amounts["full_reduction"],
        member_discount=amounts["member_discount"],
        total_discount=amounts["total_discount"],
        discount_capped=amounts["discount_capped"],
        final_total=amounts["final_total"],
        status="已创建",
    )
    db.add(order)
    db.flush()
    product_ids = {item.product.name: item.product.id for item in lines}
    for line in amounts["lines"]:
        db.add(
            OrderItem(
                order_id=order.id,
                product_id=product_ids.get(line["name"], ""),
                product_name=line["name"],
                qty=line["qty"],
                unit_price=line["unit_price"],
                line_total=line["line_total"],
            )
        )
    # 关闭购物车：下次加购会开新购物车
    for item in lines:
        db.delete(item)
    if cart is not None:
        cart.status = "ordered"
    db.flush()
    db.refresh(order)
    return order_to_dict(order)


def cancel_order(db: Session, order_no: str) -> dict:
    """取消订单：回滚库存并把状态改为"已取消"（店员人工通道）。

    Args:
        db: 数据库会话。
        order_no: 订单号。

    Returns:
        dict: {"ok": True, "order_no", "status"} 或 {"error": ...}。
    """
    order = db.query(Order).filter(Order.order_no == order_no).first()
    if order is None:
        return {"error": f"未找到订单：{order_no}"}
    if order.status == "已取消":
        return {"error": f"订单 {order_no} 已是已取消状态"}

    from app.domain.pricing import find_product  # 局部导入避免循环依赖

    for line in order.items:
        product = find_product(db, line.product_name)
        if product is not None:
            product.stock += line.qty
    order.status = "已取消"
    from app.models import utcnow

    order.cancelled_at = utcnow()
    db.flush()
    return {"ok": True, "order_no": order.order_no, "status": order.status}


def list_orders(db: Session, user_id: str = "", limit: int = 50) -> list[dict]:
    """订单列表（按创建时间倒序）。

    Args:
        db: 数据库会话。
        user_id: 顾客标识；为空表示全部（店员视角）。
        limit: 返回条数上限。

    Returns:
        list: 订单字典列表。
    """
    q = db.query(Order)
    if user_id:
        q = q.filter(Order.user_id == user_id)
    return [order_to_dict(o) for o in q.order_by(Order.id.desc()).limit(limit).all()]


def get_order(db: Session, order_no: str) -> dict:
    """查询单个订单。"""
    order = db.query(Order).filter(Order.order_no == order_no).first()
    if order is None:
        return {"error": f"未找到订单：{order_no}"}
    return order_to_dict(order)
