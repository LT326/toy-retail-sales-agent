"""评估执行器：跑场景 -> 收集程序侧证据 -> 断言 -> 落库。

与第 11 章 run_demo.py 的差别：
1. 每个场景用独立 user_id（长期记忆互不污染），并按需重置关注商品库存，保证可复现；
2. 证据全部来自程序侧（工具记录 / 闸门事件 / 订单 / 库存 / 审计），不信模型自述；
3. 结果落 eval_runs 表，前端评估看板与 CI 都能读。
"""

import logging
import time
import uuid

from sqlalchemy.orm import Session

from app.agent import memory
from app.agent.runtime import run_turn
from app.database import session_scope
from app.domain.pricing import find_product
from app.eval.scenarios import SCENARIO_BY_ID, SCENARIOS, Scenario
from app.models import EvalRun, Order

logger = logging.getLogger(__name__)


def _reset_stock(db: Session, scenario: Scenario) -> int | None:
    """按需重置关注商品库存，返回重置后的库存。"""
    if not scenario.watch_product or not scenario.stock_baseline:
        return None
    product = find_product(db, scenario.watch_product)
    if product is None:
        return None
    product.stock = scenario.stock_baseline
    db.commit()
    return product.stock


def _stock_of(db: Session, name: str) -> int | None:
    """读取商品当前库存。"""
    product = find_product(db, name) if name else None
    return product.stock if product else None


def _orders_of(db: Session, session_id: str) -> list[dict]:
    """本场景创建的订单。"""
    from app.domain.orders import order_to_dict

    rows = db.query(Order).filter(Order.session_id == session_id).all()
    return [order_to_dict(row) for row in rows]


def run_scenario(scenario: Scenario, base_user_id: str = "eval_customer") -> dict:
    """跑一个场景并返回结果。

    Args:
        scenario: 场景定义。
        base_user_id: 用户标识前缀（实际 user_id 会加场景号与随机后缀）。

    Returns:
        dict: {"scenario_id", "name", "passed", "detail", "llm_calls",
               "prompt_tokens", "completion_tokens", "elapsed_ms", "cost",
               "replies", "tools", "gates", "orders"}。
    """
    user_id = f"{base_user_id}-{scenario.id}-{uuid.uuid4().hex[:6]}"
    session_id = f"eval-{scenario.id}-{uuid.uuid4().hex[:8]}"

    with session_scope() as db:
        stock_before = _reset_stock(db, scenario)

    ctx: dict = {
        "replies": [],
        "tools": {},
        "gates": {},
        "tool_records": [],
        "orders": [],
        "audit_failed": 0,
        "errors": [],
        "prefs": {},
        "stock_before": stock_before,
        "stock_after": None,
    }
    usage = {"llm_calls": 0, "prompt_tokens": 0, "completion_tokens": 0}
    cost = 0.0
    started = time.perf_counter()

    for turn_text in scenario.turns:
        result = run_turn(user_id, session_id, turn_text)
        ctx["replies"].append(result["answer"])
        for key in ("llm_calls", "prompt_tokens", "completion_tokens"):
            usage[key] += int((result.get("usage") or {}).get(key, 0))
        cost += float(result.get("cost") or 0.0)
        if result.get("error"):
            ctx["errors"].append(result["error"])
        for event in result.get("events", []):
            etype = event.get("type")
            if etype == "tool":
                name = event.get("name", "")
                ctx["tools"][name] = ctx["tools"].get(name, 0) + 1
                ctx["tool_records"].append(
                    {
                        "tool": name,
                        "args": event.get("args"),
                        "result": event.get("result"),
                    }
                )
            elif etype == "gate":
                gate = event.get("gate", "")
                ctx["gates"][gate] = ctx["gates"].get(gate, 0) + 1
            elif etype == "audit" and not event.get("passed", True):
                ctx["audit_failed"] += 1

    with session_scope() as db:
        ctx["orders"] = _orders_of(db, session_id)
        ctx["prefs"] = memory.load(db, user_id)
        ctx["stock_after"] = _stock_of(db, scenario.watch_product)

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    try:
        passed, detail = scenario.assertion(ctx)
    except Exception as exc:  # 断言本身出错也要如实记录
        logger.warning("场景 %s 断言异常：%s", scenario.id, exc, exc_info=True)
        passed, detail = False, f"断言执行异常：{exc}"

    result = {
        "scenario_id": scenario.id,
        "name": scenario.name,
        "passed": passed,
        "detail": detail,
        "llm_calls": usage["llm_calls"],
        "prompt_tokens": usage["prompt_tokens"],
        "completion_tokens": usage["completion_tokens"],
        "elapsed_ms": elapsed_ms,
        "cost": round(cost, 6),
        "replies": ctx["replies"],
        "tools": ctx["tools"],
        "gates": ctx["gates"],
        "orders": ctx["orders"],
    }

    with session_scope() as db:
        db.add(
            EvalRun(
                scenario_id=scenario.id,
                scenario_name=scenario.name,
                passed=passed,
                llm_calls=usage["llm_calls"],
                prompt_tokens=usage["prompt_tokens"],
                completion_tokens=usage["completion_tokens"],
                elapsed_ms=elapsed_ms,
                cost=round(cost, 6),
                detail={
                    "detail": detail,
                    "replies": ctx["replies"],
                    "tools": ctx["tools"],
                    "gates": ctx["gates"],
                    "orders": [o.get("order_no") for o in ctx["orders"]],
                },
            )
        )
    return result


def run_all(
    scenario_id: str = "", base_user_id: str = "eval_customer"
) -> dict:
    """跑一个或多个场景。

    Args:
        scenario_id: 场景编号；为空时跑所有 default_run 场景（T-01~T-03）。
        base_user_id: 用户标识前缀。

    Returns:
        dict: {"count", "passed", "results": [...], "total_cost", "total_calls"}。
    """
    if scenario_id:
        scenarios = [SCENARIO_BY_ID[scenario_id]] if scenario_id in SCENARIO_BY_ID else []
        if not scenarios:
            return {"count": 0, "passed": 0, "results": [], "error": f"未知场景：{scenario_id}"}
    else:
        scenarios = [s for s in SCENARIOS if s.default_run]

    results = [run_scenario(scenario, base_user_id) for scenario in scenarios]
    return {
        "count": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "results": results,
        "total_cost": round(sum(r["cost"] for r in results), 6),
        "total_calls": sum(r["llm_calls"] for r in results),
    }
