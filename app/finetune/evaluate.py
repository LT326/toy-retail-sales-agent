"""微调前后话术风格对比（迭代方向 3 的验收）。

口径：同一批提示（都用【精简版系统提示词】）分别打到基座模型与微调模型，
用 app.finetune.style 的四个客观指标打分，对比合规率。

为什么这样设计：微调的目标是"把风格训进模型、蒸馏掉长提示词"，
所以评估必须都在短提示下做 —— 否则测出来的是提示词的功劳，不是模型的。

用法：
    uv run python -m app.finetune.evaluate --candidate ft-xxxx
    uv run python -m app.finetune.evaluate --candidate ft-xxxx --out finetune_data/eval.json
"""

import argparse
import json
import logging
from pathlib import Path

from app.agent.llm import build_llm
from app.finetune.style import score_reply, summarize
from app.finetune.synth import DISTILLED_SYSTEM, SEEDS

logger = logging.getLogger(__name__)


def _run_model(model: str, prompts: list[dict]) -> list[dict]:
    """把同一批提示打到一个模型上，返回每条的风格得分。"""
    llm = build_llm(model=model, temperature=0.2, max_tokens=300)
    scores: list[dict] = []
    for item in prompts:
        try:
            resp = llm.invoke(
                [
                    {"role": "system", "content": DISTILLED_SYSTEM},
                    {"role": "user", "content": item["user"]},
                ]
            )
            reply = (resp.content or "").strip()
        except Exception as exc:
            logger.warning("模型 %s 调用失败：%s", model, exc)
            reply = ""
        scores.append(
            {
                "category": item["category"],
                "user": item["user"],
                "reply": reply,
                "metrics": score_reply(reply, allowed_money=item["allowed"]),
            }
        )
    return scores


def build_prompts() -> list[dict]:
    """评估提示集：直接复用合成数据的种子场景（意图相同、措辞不同）。"""
    import re

    prompts = []
    for seed in SEEDS:
        prompts.append(
            {
                "category": seed["category"],
                "user": seed["user"],
                "allowed": {
                    round(float(v), 2)
                    for v in re.findall(r"(\d+(?:\.\d+)?)\s*元", seed["facts"])
                },
            }
        )
    return prompts


def evaluate(base_model: str, candidate_model: str) -> dict:
    """对比两个模型的话术风格。

    Args:
        base_model: 基座模型名。
        candidate_model: 微调模型名（ft-xxxx）。

    Returns:
        dict: {"base": {...}, "candidate": {...}, "samples": [...]}。
    """
    prompts = build_prompts()
    base_scores = _run_model(base_model, prompts)
    candidate_scores = _run_model(candidate_model, prompts)
    return {
        "base_model": base_model,
        "candidate_model": candidate_model,
        "base": summarize([s["metrics"] for s in base_scores]),
        "candidate": summarize([s["metrics"] for s in candidate_scores]),
        "samples": [
            {
                "category": b["category"],
                "user": b["user"],
                "base_reply": b["reply"],
                "candidate_reply": c["reply"],
                "base_compliant": b["metrics"]["compliant"],
                "candidate_compliant": c["metrics"]["compliant"],
            }
            for b, c in zip(base_scores, candidate_scores, strict=False)
        ],
    }


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="微调前后话术风格对比")
    parser.add_argument("--base", default="", help="基座模型，默认取配置")
    parser.add_argument("--candidate", required=True, help="微调模型 ID（ft-xxxx）")
    parser.add_argument("--out", default="", help="把完整结果写到这个 json 文件")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    from app.config import settings

    report = evaluate(args.base or settings.chat_model, args.candidate)
    print("=" * 60)
    base_line = json.dumps(report["base"], ensure_ascii=False)
    cand_line = json.dumps(report["candidate"], ensure_ascii=False)
    print(f"基座模型 {report['base_model']}：{base_line}")
    print(f"微调模型 {report['candidate_model']}：{cand_line}")
    print("=" * 60)
    for sample in report["samples"]:
        flag = "改善" if sample["candidate_compliant"] and not sample["base_compliant"] else ""
        print(f"[{sample['category']}] {flag}")
        print(f"  基座：{sample['base_reply'][:80]}")
        print(f"  微调：{sample['candidate_reply'][:80]}")
    if args.out:
        path = Path(args.out)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[evaluate] 完整报告 -> {path}")


if __name__ == "__main__":
    main()
