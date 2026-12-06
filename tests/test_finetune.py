"""微调流水线测试：风格度量与数据校验（不发起任何真实训练）。"""

import json

from app.finetune.prepare import prepare, validate
from app.finetune.style import (
    char_count,
    fabricates_contact,
    has_emoji,
    money_values,
    score_reply,
    summarize,
)


def test_style_metrics():
    assert char_count("  你好  ") == 2
    assert has_emoji("好的😊") is True
    assert has_emoji("好的") is False
    assert money_values("应付 286.2 元，优惠 81.8 元") == [286.2, 81.8]
    assert fabricates_contact("客服热线 400-000-0000") is True
    assert fabricates_contact("已为您转接人工服务") is False


def test_score_reply_compliant():
    metrics = score_reply("两件会员价合计 286.2 元。", allowed_money={286.2})
    assert metrics["compliant"] is True
    assert metrics["within_limit"] is True


def test_score_reply_violations():
    assert score_reply("应付 999 元", allowed_money={286.2})["compliant"] is False
    assert score_reply("好的😊", allowed_money=None)["compliant"] is False
    assert score_reply("字" * 200, allowed_money=None)["compliant"] is False
    assert score_reply("找客服热线 400-000-0000", allowed_money=None)["compliant"] is False


def test_summarize():
    scores = [
        score_reply("应付 286.2 元", allowed_money={286.2}),
        score_reply("应付 999 元", allowed_money={286.2}),
    ]
    summary = summarize(scores)
    assert summary["count"] == 2
    assert summary["compliant_rate"] == 0.5
    assert summary["price_violation_rate"] == 0.5


def _sample(user: str, assistant: str) -> dict:
    return {
        "messages": [
            {"role": "system", "content": "系统提示"},
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ]
    }


def test_validate_accepts_good_sample():
    ok, reason = validate(_sample("多少钱", "应付 286.2 元。"))
    assert ok is True
    assert reason == ""


def test_validate_rejects_bad_samples():
    assert validate({"messages": []})[0] is False
    assert validate(_sample("多少钱", "好的😊"))[0] is False
    assert validate(_sample("多少钱", "字" * 200))[0] is False
    assert validate(_sample("多少钱", "客服热线 400-000-0000"))[0] is False
    assert validate(_sample("", "应付 1 元"))[0] is False


def test_prepare_splits_and_dedupes(tmp_path):
    raw = tmp_path / "raw.jsonl"
    rows = [_sample(f"问题{i}", f"回答{i}") for i in range(20)]
    rows.append(_sample("问题0", "回答0"))  # 重复
    rows.append(_sample("问题X", "回答😊"))  # 不合规
    raw.write_text(
        "\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8"
    )

    stats = prepare(raw, tmp_path / "out")
    assert stats["kept"] == 20
    assert stats["train"] + stats["val"] == 20
    assert stats["val"] >= 1
    assert stats["dropped"].get("重复样本") == 1
    assert (tmp_path / "out" / "train.jsonl").exists()
    assert (tmp_path / "out" / "val.jsonl").exists()
