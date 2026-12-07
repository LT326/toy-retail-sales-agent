"""长期记忆：顾客偏好跨会话持久化（迭代方向 4）。

抽取策略是"规则优先 + LLM 兜底"：
1. 规则抽取（正则）零成本、确定性强，覆盖会员/年龄/预算/兴趣四类高频事实；
2. 规则没命中但句子像在陈述偏好时，才用一次 LLM 结构化抽取（JSON 输出）；
3. 落库时记录 source（rule/llm）与 confidence，供后续"低置信度不注入"策略使用。

这样既把第 11 章的规则版升级成 LLM 版，又不会让每轮都多一次调用。
"""

import json
import logging
import re

from sqlalchemy.orm import Session

from app.agent.llm import build_llm, text_of
from app.agent.prompts import MEMORY_EXTRACT_PROMPT
from app.config import settings
from app.models import UserPreference

logger = logging.getLogger(__name__)

# 规则抽取用的兴趣词典（与第 11 章保持一致）
INTEREST_MAP = {
    "恐龙": "动物", "动物": "动物", "熊": "动物",
    "积木": "积木", "拼图": "拼图", "画": "绘画",
    "画画": "绘画", "车": "车", "汽车": "车",
    "科学": "科学", "实验": "科学", "娃娃": "娃娃",
    "公主": "娃娃", "毛绒": "毛绒",
}

# 句子像在陈述偏好（规则未命中时才考虑调 LLM）
PREFERENCE_HINT_RE = re.compile(r"我|孩子|宝宝|儿子|女儿|预算|喜欢|会员|岁|以内")

# 纯交易动作句（下单/加购/确认…）不含偏好事实，直接跳过 LLM 抽取，省一次调用
TRANSACTIONAL_RE = re.compile(r"下单|加购|购物车|确认|清空|结算|先不下|再想想|不要了")

RULE_CONFIDENCE = 1.0
LLM_CONFIDENCE = 0.8


def rule_extract(text: str) -> dict:
    """用正则从顾客消息里抽取偏好（零 LLM 成本）。

    Args:
        text: 顾客消息原文。

    Returns:
        dict: 抽取到的偏好（可能为空）。
    """
    prefs: dict = {}
    if not text:
        return prefs
    if re.search(r"我是.{0,6}会员|有.{0,4}会员卡|办了?会员|开通了?会员", text):
        prefs["is_member"] = True
    m = re.search(r"(\d{1,2})\s*岁", text)
    if m:
        prefs["child_age"] = int(m.group(1))
    m = re.search(r"预算\s*(\d+)|(\d+)\s*(?:元|块)?以内", text)
    if m:
        prefs["budget"] = int(m.group(1) or m.group(2))
    found = [v for k, v in INTEREST_MAP.items() if k in text]
    if found:
        prefs["interest"] = found[0]
    return prefs


def llm_extract(text: str) -> dict:
    """用一次 LLM 调用做结构化抽取（JSON 输出）。

    Args:
        text: 顾客消息原文。

    Returns:
        dict: 抽取到的偏好；解析失败或无有效字段时为空字典。
    """
    try:
        llm = build_llm(temperature=0.0, max_tokens=200)
        resp = llm.invoke(
            [
                {"role": "system", "content": MEMORY_EXTRACT_PROMPT},
                {"role": "user", "content": text},
            ]
        )
        raw = text_of(resp).strip()
        # 容忍模型把 JSON 包在 ```json 里
        raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
        data = json.loads(raw)
    except Exception as exc:  # 抽取失败不影响主流程
        logger.warning("记忆 LLM 抽取失败：%s", exc)
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    if isinstance(data.get("is_member"), bool):
        out["is_member"] = data["is_member"]
    if isinstance(data.get("child_age"), int):
        out["child_age"] = data["child_age"]
    if isinstance(data.get("budget"), int):
        out["budget"] = data["budget"]
    if isinstance(data.get("interest"), str) and data["interest"].strip():
        out["interest"] = data["interest"].strip()
    return out


def save(db: Session, user_id: str, prefs: dict, source: str, confidence: float) -> None:
    """合并写入偏好（同一 user_id + key 覆盖更新）。"""
    for key, value in prefs.items():
        row = (
            db.query(UserPreference)
            .filter(UserPreference.user_id == user_id, UserPreference.key == key)
            .first()
        )
        if row is None:
            row = UserPreference(user_id=user_id, key=key)
            db.add(row)
        row.value = {"value": value}
        row.source = source
        row.confidence = confidence
    db.flush()


def load(db: Session, user_id: str) -> dict:
    """读取某顾客的全部偏好。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。

    Returns:
        dict: {key: value}。
    """
    rows = db.query(UserPreference).filter(UserPreference.user_id == user_id).all()
    out: dict = {}
    for row in rows:
        value = row.value
        if isinstance(value, dict) and "value" in value:
            out[row.key] = value["value"]
        else:
            out[row.key] = value
    return out


def extract_and_save(db: Session, user_id: str, text: str) -> dict:
    """抽取并持久化偏好，返回合并后的完整偏好。

    Args:
        db: 数据库会话。
        user_id: 顾客标识。
        text: 顾客消息原文。

    Returns:
        dict: 该顾客当前的全部偏好。
    """
    prefs = rule_extract(text)
    if prefs:
        save(db, user_id, prefs, source="rule", confidence=RULE_CONFIDENCE)
    elif (
        settings.memory_llm_extract
        and text
        and len(text) >= 6
        and PREFERENCE_HINT_RE.search(text)
        and not TRANSACTIONAL_RE.search(text)
    ):
        llm_prefs = llm_extract(text)
        if llm_prefs:
            save(db, user_id, llm_prefs, source="llm", confidence=LLM_CONFIDENCE)
    return load(db, user_id)
