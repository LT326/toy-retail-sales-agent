"""长期记忆测试：规则抽取、LLM 结构化抽取、落库与读取。"""

from app.agent import memory
from app.agent.llm import set_llm_factory
from tests.fakes import FakeLLM, ai, factory_for


def test_rule_extract_member_age_budget_interest():
    prefs = memory.rule_extract("我是店里的会员，孩子4岁，预算200以内，喜欢恐龙")
    assert prefs["is_member"] is True
    assert prefs["child_age"] == 4
    assert prefs["budget"] == 200
    assert prefs["interest"] == "动物"


def test_rule_extract_empty():
    assert memory.rule_extract("你好") == {}
    assert memory.rule_extract("") == {}


def test_save_and_load(db):
    memory.save(db, "u1", {"is_member": True, "child_age": 4}, source="rule", confidence=1.0)
    db.commit()
    loaded = memory.load(db, "u1")
    assert loaded == {"is_member": True, "child_age": 4}

    # 覆盖更新同一个 key
    memory.save(db, "u1", {"child_age": 5}, source="llm", confidence=0.8)
    db.commit()
    assert memory.load(db, "u1")["child_age"] == 5


def test_extract_and_save_uses_rules(db):
    prefs = memory.extract_and_save(db, "u1", "我是会员，预算300以内")
    assert prefs["is_member"] is True
    assert prefs["budget"] == 300


def test_llm_extract_parses_json(monkeypatch):
    fake = FakeLLM(
        [ai('{"is_member": null, "child_age": 6, "budget": null, "interest": "科学"}')]
    )
    set_llm_factory(factory_for(fake))
    try:
        prefs = memory.llm_extract("我家宝宝今年六岁，特别爱做实验")
    finally:
        set_llm_factory(None)
    assert prefs == {"child_age": 6, "interest": "科学"}


def test_llm_extract_tolerates_code_fence(monkeypatch):
    raw = (
        "```json\n"
        '{"is_member": true, "child_age": null, "budget": null, "interest": null}\n'
        "```"
    )
    fake = FakeLLM([ai(raw)])
    set_llm_factory(factory_for(fake))
    try:
        prefs = memory.llm_extract("我有会员卡")
    finally:
        set_llm_factory(None)
    assert prefs == {"is_member": True}


def test_llm_extract_survives_bad_output(monkeypatch):
    fake = FakeLLM([ai("这不是 JSON")])
    set_llm_factory(factory_for(fake))
    try:
        assert memory.llm_extract("随便说点什么") == {}
    finally:
        set_llm_factory(None)
