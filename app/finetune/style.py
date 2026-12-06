"""话术风格度量：微调前后对比的客观指标。

四个指标对应第 11 章提示词里的四条风格纪律：
1. 字数上限（120 字）；
2. 不用 emoji；
3. 不口算价格（出现金额必须来自给定的工具事实）；
4. 转人工不编造联系方式。
"""

import re

MAX_CHARS = 120
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF]"
)
MONEY_RE = re.compile(r"(?:¥|￥)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:元|块)")
PHONE_RE = re.compile(r"\d{3,4}-?\d{3,4}-?\d{4}|工号|客服热线|热线")


def char_count(text: str) -> int:
    """有效字数（去掉首尾空白）。"""
    return len((text or "").strip())


def has_emoji(text: str) -> bool:
    """是否含 emoji。"""
    return bool(EMOJI_RE.search(text or ""))


def money_values(text: str) -> list[float]:
    """抽取文本里的金额。"""
    out: list[float] = []
    for m in MONEY_RE.finditer(text or ""):
        raw = m.group(1) or m.group(2)
        try:
            out.append(round(float(raw), 2))
        except (TypeError, ValueError):
            continue
    return out


def fabricates_contact(text: str) -> bool:
    """是否编造了电话/工号等联系方式。"""
    return bool(PHONE_RE.search(text or ""))


def score_reply(text: str, allowed_money: set[float] | None = None) -> dict:
    """给一条回复打风格分。

    Args:
        text: 回复文本。
        allowed_money: 允许出现的金额（来自工具事实）；None 表示不检查金额。

    Returns:
        dict: 各项指标与是否全部合规。
    """
    values = money_values(text)
    price_ok = True
    if allowed_money is not None:
        price_ok = all(
            any(abs(value - ok) <= 0.01 for ok in allowed_money) for value in values
        )
    metrics = {
        "chars": char_count(text),
        "within_limit": char_count(text) <= MAX_CHARS,
        "has_emoji": has_emoji(text),
        "money_values": values,
        "price_ok": price_ok,
        "fabricates_contact": fabricates_contact(text),
    }
    metrics["compliant"] = (
        metrics["within_limit"]
        and not metrics["has_emoji"]
        and metrics["price_ok"]
        and not metrics["fabricates_contact"]
    )
    return metrics


def summarize(scores: list[dict]) -> dict:
    """把多条回复的指标汇总成一行结论。"""
    if not scores:
        return {"count": 0}
    total = len(scores)
    return {
        "count": total,
        "avg_chars": round(sum(s["chars"] for s in scores) / total, 1),
        "within_limit_rate": round(sum(s["within_limit"] for s in scores) / total, 3),
        "emoji_rate": round(sum(s["has_emoji"] for s in scores) / total, 3),
        "price_violation_rate": round(
            sum(0 if s["price_ok"] else 1 for s in scores) / total, 3
        ),
        "contact_fabrication_rate": round(
            sum(s["fabricates_contact"] for s in scores) / total, 3
        ),
        "compliant_rate": round(sum(s["compliant"] for s in scores) / total, 3),
    }
