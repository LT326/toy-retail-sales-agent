"""计价审计：给每次报价"第二双眼睛"（迭代方向 2）。

判定口径与确认闸门同源 —— 只认程序侧工具记录：
1. 从本轮所有工具返回里收集合法金额（价格字段白名单）；
2. 从回答里抽取带"元/块/¥"标记的金额；
3. 出现合法清单之外的金额即判违规（价格幻觉），交由审计 Agent 重写，
   重写后仍违规则退回确定性话术。

这样价格幻觉率在程序层被压到 0，而不是靠提示词自觉。
"""

import re

from app.domain.pricing import MONEY_KEYS

# 金额抽取：必须带货币标记，避免把"4岁""25件"误判成金额
MONEY_RE = re.compile(r"(?:¥|￥)\s*(\d+(?:\.\d+)?)|(\d+(?:\.\d+)?)\s*(?:元|块)")

TOLERANCE = 0.01


def collect_allowed_money(tool_records: list[dict]) -> set[float]:
    """从工具返回里收集所有合法金额。

    Args:
        tool_records: 本轮工具调用记录 [{"tool", "args", "result"}, ...]。

    Returns:
        set[float]: 合法金额集合。
    """
    allowed: set[float] = set()

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if key in MONEY_KEYS and isinstance(value, (int, float)):
                    allowed.add(round(float(value), 2))
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for record in tool_records:
        walk(record.get("result"))
    return allowed


def extract_money(text: str) -> list[float]:
    """从回答文本里抽取金额数字。"""
    out: list[float] = []
    for m in MONEY_RE.finditer(text or ""):
        raw = m.group(1) or m.group(2)
        try:
            out.append(round(float(raw), 2))
        except (TypeError, ValueError):
            continue
    return out


def find_violations(answer: str, allowed: set[float]) -> list[float]:
    """找出回答里不在合法清单中的金额。

    Args:
        answer: 模型回答。
        allowed: 合法金额集合。

    Returns:
        list[float]: 违规金额（去重、保持出现顺序）。
    """
    violations: list[float] = []
    for value in extract_money(answer):
        if any(abs(value - ok) <= TOLERANCE for ok in allowed):
            continue
        if value not in violations:
            violations.append(value)
    return violations


def audit(
    answer: str,
    tool_records: list[dict],
    extra_allowed: set[float] | None = None,
) -> dict:
    """执行一次价格审计。

    Args:
        answer: 待审计回答。
        tool_records: 本轮工具调用记录。
        extra_allowed: 额外允许的金额。顾客自己说出口的金额（如"预算 200 元"）
            属于复述而非报价，不算价格幻觉，因此要放行。

    Returns:
        dict: {"passed": bool, "violations": [...], "allowed": [...]}。
    """
    allowed = collect_allowed_money(tool_records)
    if extra_allowed:
        allowed |= {round(float(value), 2) for value in extra_allowed}
    violations = find_violations(answer, allowed)
    return {
        "passed": not violations,
        "violations": violations,
        "allowed": sorted(allowed),
    }
