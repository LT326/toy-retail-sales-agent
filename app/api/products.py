"""商品、购物车、订单接口（REST 侧的业务操作，与 Agent 工具共用同一套领域函数）。

注意：这里没有任何计价逻辑 —— 金额一律来自 app.domain.pricing.calc_price。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.database import get_db
from app.domain import cart as cart_domain
from app.domain import catalog, orders
from app.schemas import CartAddRequest

router = APIRouter(prefix="/api", tags=["retail"])


@router.get("/products")
def list_products(
    keyword: str = "",
    age_group: str = "",
    max_price: float | None = None,
    db: Session = Depends(get_db),
) -> dict:
    """商品检索（与 Agent 的 search_products 同一实现）。"""
    return catalog.search_products(
        db, keyword=keyword, age_group=age_group, max_price=max_price
    )


@router.get("/products/{name}")
def product_detail(name: str, db: Session = Depends(get_db)) -> dict:
    """商品详情。"""
    result = catalog.get_product_detail(db, name)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.get("/cart")
def get_cart(user_id: str = "demo_customer", db: Session = Depends(get_db)) -> dict:
    """查看购物车。"""
    items = cart_domain.cart_summary(db, user_id)
    return {"user_id": user_id, "count": len(items), "items": items}


@router.post("/cart/items")
def add_cart_item(req: CartAddRequest, db: Session = Depends(get_db)) -> dict:
    """加购（校验库存）。"""
    result = cart_domain.add_to_cart(db, req.user_id, req.name, req.qty)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    db.commit()
    return result


@router.delete("/cart")
def clear_cart(user_id: str = "demo_customer", db: Session = Depends(get_db)) -> dict:
    """清空购物车。"""
    result = cart_domain.clear_cart(db, user_id)
    db.commit()
    return result


@router.get("/orders")
def list_orders(
    user_id: str = "", limit: int = 50, db: Session = Depends(get_db)
) -> dict:
    """订单列表（user_id 为空表示店员视角看全部）。"""
    rows = orders.list_orders(db, user_id=user_id, limit=limit)
    return {"count": len(rows), "orders": rows}


@router.get("/orders/{order_no}")
def order_detail(order_no: str, db: Session = Depends(get_db)) -> dict:
    """订单详情。"""
    result = orders.get_order(db, order_no)
    if "error" in result:
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/orders/{order_no}/cancel")
def cancel_order(order_no: str, db: Session = Depends(get_db)) -> dict:
    """取消订单并回滚库存（店员人工通道，对应需求 FR-08）。"""
    result = orders.cancel_order(db, order_no)
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    db.commit()
    return result
