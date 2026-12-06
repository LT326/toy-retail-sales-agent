"""CLI 验收：跑场景化评估并打印结论（对应第 11 章 run_demo.py 的验收口径）。

用法：
    uv run python scripts/run_demo.py                # 跑默认三场景 T-01~T-03
    uv run python scripts/run_demo.py --all          # 跑全部 8 个场景
    uv run python scripts/run_demo.py --scenario T-04
退出码：全部通过为 0，否则为 1（可直接用于 CI）。
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.eval.runner import run_all  # noqa: E402
from app.eval.scenarios import SCENARIOS  # noqa: E402


def main() -> int:
    """解析参数并运行评估。"""
    parser = argparse.ArgumentParser(description="星橙玩具销售智能体 · 场景化验收")
    parser.add_argument("--all", action="store_true", help="跑全部场景")
    parser.add_argument("--scenario", default="", help="只跑指定场景，如 T-04")
    parser.add_argument("--user-id", default="cli_eval", help="评估用户标识前缀")
    args = parser.parse_args()

    if args.scenario:
        summary = run_all(scenario_id=args.scenario, base_user_id=args.user_id)
    elif args.all:
        results = []
        from app.eval.runner import run_scenario

        for scenario in SCENARIOS:
            results.append(run_scenario(scenario, args.user_id))
        summary = {
            "count": len(results),
            "passed": sum(1 for r in results if r["passed"]),
            "results": results,
            "total_cost": round(sum(r["cost"] for r in results), 6),
            "total_calls": sum(r["llm_calls"] for r in results),
        }
    else:
        summary = run_all(base_user_id=args.user_id)

    print("=" * 68)
    print("星橙玩具销售智能体 · 场景化验收")
    print("=" * 68)
    for result in summary.get("results", []):
        flag = "通过" if result["passed"] else "失败"
        print(f"[{flag}] {result['scenario_id']} {result['name']}")
        print(f"       结论：{result['detail']}")
        for turn_index, reply in enumerate(result["replies"], start=1):
            print(f"       第{turn_index}轮回答：{reply}")
        print(
            f"       LLM {result['llm_calls']} 次 | token "
            f"{result['prompt_tokens']}+{result['completion_tokens']} | "
            f"{result['elapsed_ms']}ms | 估算 {result['cost']} 元"
        )
        print("-" * 68)

    print(
        f"总计：{summary.get('passed', 0)}/{summary.get('count', 0)} 通过 | "
        f"LLM {summary.get('total_calls', 0)} 次 | "
        f"估算成本 {summary.get('total_cost', 0)} 元"
    )
    if summary.get("error"):
        print(f"错误：{summary['error']}")
        return 1
    return 0 if summary.get("passed", 0) == summary.get("count", 0) else 1


if __name__ == "__main__":
    sys.exit(main())
