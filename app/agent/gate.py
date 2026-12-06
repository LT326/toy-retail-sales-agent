"""确认闸门：create_order 高危动作的程序侧判定（设计文档 5.1）。

核心原则：
1. 判定依据只有顾客最新一条原话，模型输出不影响判定 —— 即使模型伪造
   "顾客已确认"，闸门照样拒绝放行；
2. 拒绝优先于确认：防止"先不下"被"确定"子串误判；
3. 三种走向的对外话术全部由程序生成，不经模型转述（既防注入又省一次调用）。
"""

import re

# 顾客明确确认
CONFIRM_RE = re.compile(r"确认|确定下单|就这么定了?|可以下单")
# 顾客明确拒绝（优先匹配）
REFUSE_RE = re.compile(r"先不下|不下单|不下|再想想|再看看|不要了|暂不|取消下单")

# 三种走向
DECLINED = "declined"
EXECUTED = "executed"
NEED_CONFIRMATION = "need_confirmation"


def judge(last_user_text: str) -> str:
    """根据顾客最新原话判定闸门走向。

    Args:
        last_user_text: 顾客最新一条消息原文。

    Returns:
        str: DECLINED / EXECUTED / NEED_CONFIRMATION 之一。
    """
    text = last_user_text or ""
    if REFUSE_RE.search(text):
        return DECLINED
    if CONFIRM_RE.search(text):
        return EXECUTED
    return NEED_CONFIRMATION
