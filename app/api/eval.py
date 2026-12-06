"""评估接口：场景清单、一键运行、历史结果。"""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.eval.runner import run_all
from app.eval.scenarios import SCENARIOS
from app.models import EvalRun
from app.schemas import EvalRunRequest

router = APIRouter(prefix="/api/eval", tags=["eval"])


@router.get("/scenarios")
def list_scenarios() -> dict:
    """场景清单（含是否默认运行）。"""
    return {
        "count": len(SCENARIOS),
        "scenarios": [
            {
                "id": s.id,
                "name": s.name,
                "turns": s.turns,
                "default_run": s.default_run,
                "watch_product": s.watch_product,
            }
            for s in SCENARIOS
        ],
    }


@router.post("/run")
def run_eval(req: EvalRunRequest) -> dict:
    """跑评估（默认跑 T-01~T-03；传 scenario_id 跑指定场景）。

    注意：会真实调用大模型，产生 token 费用。
    """
    return run_all(scenario_id=req.scenario_id, base_user_id=req.user_id)


@router.get("/runs")
def list_runs(limit: int = 50, db: Session = Depends(get_db)) -> dict:
    """历史评估结果（按时间倒序）。"""
    rows = db.query(EvalRun).order_by(EvalRun.id.desc()).limit(limit).all()
    return {
        "count": len(rows),
        "runs": [
            {
                "id": row.id,
                "scenario_id": row.scenario_id,
                "scenario_name": row.scenario_name,
                "passed": row.passed,
                "llm_calls": row.llm_calls,
                "prompt_tokens": row.prompt_tokens,
                "completion_tokens": row.completion_tokens,
                "elapsed_ms": row.elapsed_ms,
                "cost": row.cost,
                "detail": row.detail,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ],
    }
