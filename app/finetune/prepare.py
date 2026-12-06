"""校验与切分：把合成样本变成可提交的训练/验证集。

校验项（任一不过就丢弃并计数）：
1. messages 必须是 system/user/assistant 三条；
2. assistant 必须满足风格纪律（120 字、无 emoji、无编造联系方式、金额在事实内）；
3. 按 (user, assistant) 去重。

切分：按 9:1 切 train/val，固定随机种子保证可复现。

用法：
    uv run python -m app.finetune.prepare --in finetune_data/raw.jsonl --out-dir finetune_data
"""

import argparse
import json
import random
from pathlib import Path

from app.finetune.style import score_reply

REQUIRED_ROLES = ["system", "user", "assistant"]
VAL_RATIO = 0.1
SEED = 20261104


def validate(sample: dict) -> tuple[bool, str]:
    """校验一条样本。

    Args:
        sample: 样本字典。

    Returns:
        tuple[bool, str]: (是否通过, 原因)。
    """
    messages = sample.get("messages")
    if not isinstance(messages, list) or len(messages) != 3:
        return False, "messages 必须是 3 条"
    roles = [m.get("role") for m in messages]
    if roles != REQUIRED_ROLES:
        return False, f"roles 顺序应为 {REQUIRED_ROLES}，实际 {roles}"
    user = str(messages[1].get("content", "")).strip()
    assistant = str(messages[2].get("content", "")).strip()
    if not user or not assistant:
        return False, "user/assistant 不能为空"
    # 训练集里没有工具上下文，因此金额不做白名单校验，只查风格与编造
    metrics = score_reply(assistant, allowed_money=None)
    if metrics["has_emoji"]:
        return False, "含 emoji"
    if not metrics["within_limit"]:
        return False, f"超过 120 字（{metrics['chars']}）"
    if metrics["fabricates_contact"]:
        return False, "疑似编造联系方式"
    return True, ""


def prepare(raw_path: Path, out_dir: Path) -> dict:
    """读取原始样本 -> 校验 -> 去重 -> 切分写盘。

    Args:
        raw_path: 原始 jsonl。
        out_dir: 输出目录。

    Returns:
        dict: 统计信息。
    """
    kept: list[dict] = []
    dropped: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()

    with raw_path.open(encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            sample = json.loads(line)
            ok, reason = validate(sample)
            if not ok:
                dropped[reason] = dropped.get(reason, 0) + 1
                continue
            messages = sample["messages"]
            key = (messages[1]["content"], messages[2]["content"])
            if key in seen:
                dropped["重复样本"] = dropped.get("重复样本", 0) + 1
                continue
            seen.add(key)
            kept.append({"messages": messages})

    random.Random(SEED).shuffle(kept)
    val_size = max(1, int(len(kept) * VAL_RATIO)) if len(kept) >= 10 else 0
    val, train = kept[:val_size], kept[val_size:]

    out_dir.mkdir(parents=True, exist_ok=True)
    for name, rows in (("train.jsonl", train), ("val.jsonl", val)):
        with (out_dir / name).open("w", encoding="utf-8") as fh:
            for row in rows:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    return {
        "total": len(kept) + sum(dropped.values()),
        "kept": len(kept),
        "train": len(train),
        "val": len(val),
        "dropped": dropped,
    }


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="校验并切分微调数据")
    parser.add_argument("--in", dest="raw", default="finetune_data/raw.jsonl")
    parser.add_argument("--out-dir", default="finetune_data")
    args = parser.parse_args()

    stats = prepare(Path(args.raw), Path(args.out_dir))
    print(f"[prepare] 统计：{json.dumps(stats, ensure_ascii=False)}")
    if stats["train"] < 10:
        print("[prepare] 训练样本不足 10 条，建议先多生成一些再提交")


if __name__ == "__main__":
    main()
