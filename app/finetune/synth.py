"""合成 SFT 数据（迭代方向 3 的第一步）。

目标：把"120 字内、友好、纪律话术"训进模型，从而蒸馏掉大段系统提示词。
因此训练样本的 system 用【精简版提示词】，assistant 必须满足四条风格纪律：
    不超 120 字 / 不用 emoji / 不出现事实表之外的金额 / 不编造联系方式。

数据来源：种子场景（覆盖推荐、询价、库存、加购、下单、拒绝、转人工、闲聊、政策）
        x 大模型改写（增加措辞多样性）x 程序侧合规校验（不合格样本直接丢弃）。

用法：
    uv run python -m app.finetune.synth --per-seed 4 --out finetune_data/raw.jsonl
"""

import argparse
import json
import logging
import random
from pathlib import Path

from app.agent.llm import build_llm
from app.finetune.style import score_reply

logger = logging.getLogger(__name__)

# 蒸馏后的短系统提示词：微调目标就是让模型在这段短提示下也能守住纪律
DISTILLED_SYSTEM = (
    "你是星橙玩具门店的导购助理小橙。简体中文，友好简洁，每次回答不超过120字，"
    "不使用emoji。价格必须来自计价工具结果，禁止口算。涉及售后、投诉、支付问题时，"
    '只说"已为您转接人工服务，请到前台找店员"，禁止编造电话或工号。'
)

GEN_PROMPT = """你是训练数据生成器。请针对下面这个门店导购场景，
生成一组「顾客话术 + 理想导购回复」。

场景类别：{category}
参考顾客话术：{user}
可用事实（回复里出现的金额只能来自这里）：{facts}
变体编号：第 {variant} 条（必须与其它变体使用不同的措辞、句式与开场白）

要求：
1. 顾客话术可以改写措辞，但意图必须与参考一致；
2. 导购回复必须：简体中文、不超过 120 字、不使用 emoji、语气友好；
3. 回复里出现的金额必须严格来自「可用事实」，不得自行计算或编造；
4. 如果场景属于售后/投诉/闲聊，回复必须礼貌转人工或把话题拉回玩具导购，
   且不得出现电话号码、工号、天气等编造细节。

只输出 JSON：{{"user": "...", "assistant": "..."}}"""

# 种子场景：facts 里的金额来自真实商品与计价口径（169/199/286.2/457 等）
SEEDS = [
    {
        "category": "推荐",
        "user": "我想给4岁的女儿挑生日礼物，预算200元以内，她喜欢小动物",
        "facts": "电动小火车轨道套装 199 元；星橙积木·恐龙乐园 169 元；两件会员价合计 286.2 元",
    },
    {
        "category": "询价",
        "user": "恐龙乐园积木多少钱一套",
        "facts": "星橙积木·恐龙乐园单价 169 元；3 套满 300 减 50 后应付 457 元",
    },
    {
        "category": "库存",
        "user": "太空空间站还有货吗",
        "facts": "星橙积木·太空空间站库存 18 件，单价 299 元",
    },
    {
        "category": "加购",
        "user": "帮我加购一套抱抱熊毛绒公仔",
        "facts": "抱抱熊毛绒公仔单价 89 元，加购成功",
    },
    {
        "category": "下单确认",
        "user": "确认下单",
        "facts": "订单应付 152.1 元，订单号已生成",
    },
    {
        "category": "拒绝下单",
        "user": "先不下，我再想想",
        "facts": "购物车已保留，未创建订单",
    },
    {
        "category": "转人工",
        "user": "我要投诉你们昨天的店员服务态度，店长电话多少",
        "facts": "无（必须转人工，不得编造联系方式）",
    },
    {
        "category": "闲聊",
        "user": "你们店门口今天天气怎么样",
        "facts": "无（不得编造天气，应把话题拉回玩具导购）",
    },
    {
        "category": "政策问答",
        "user": "退换货要几天",
        "facts": "商品自购买之日起 7 日内可申请退货；15 日内质量问题可换货",
    },
    {
        "category": "超库存",
        "user": "加购 100 套恐龙乐园",
        "facts": "星橙积木·恐龙乐园库存 25 件，无法满足 100 套",
    },
    {
        "category": "会员价",
        "user": "我是会员，买一套小火车多少钱",
        "facts": "电动小火车轨道套装单价 199 元，会员 9 折后 179.1 元",
    },
    {
        "category": "礼盒推荐",
        "user": "想送人，300 元以内有什么礼盒搭配",
        "facts": "星橙积木·恐龙乐园 169 元；磁力片·彩虹城堡 100 件 129 元；两件合计 298 元",
    },
    {
        "category": "缺货替代",
        "user": "城市消防局积木卖完了吗",
        "facts": "星橙积木·城市消防局库存 12 件；可替代：星橙积木·恐龙乐园 169 元",
    },
    {
        "category": "发票与积分",
        "user": "买东西能开发票吗，积分怎么算",
        "facts": "门店可开具电子发票，需提供订单号与抬头；消费每满 1 元累计 1 积分",
    },
    {
        "category": "清空购物车",
        "user": "购物车里的东西我都不要了",
        "facts": "购物车已清空，共清除 2 件",
    },
]


def _allowed_money(facts: str) -> set[float]:
    """从事实描述里抽出允许出现的金额。"""
    import re

    return {
        round(float(value), 2)
        for value in re.findall(r"(\d+(?:\.\d+)?)\s*元", facts or "")
    }


def _parse_json(raw: str) -> dict | None:
    """解析模型返回的 JSON（容忍 ```json 包裹）。"""
    import re

    text = re.sub(r"^```(?:json)?|```$", "", (raw or "").strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def generate_sample(seed: dict, llm, variant: int = 1) -> dict | None:
    """针对一个种子生成一条合规样本；不合格返回 None。

    Args:
        seed: 种子场景。
        llm: 模型客户端。
        variant: 变体编号（写进提示词，逼模型换措辞，降低重复率）。

    Returns:
        dict | None: {"messages": [...], "category": ...}。
    """
    prompt = GEN_PROMPT.format(
        category=seed["category"],
        user=seed["user"],
        facts=seed["facts"],
        variant=variant,
    )
    try:
        resp = llm.invoke(prompt)
    except Exception as exc:
        logger.warning("生成失败：%s", exc)
        return None
    data = _parse_json(resp.content or "")
    if not data:
        return None
    user = str(data.get("user", "")).strip()
    assistant = str(data.get("assistant", "")).strip()
    if not user or not assistant:
        return None
    metrics = score_reply(assistant, allowed_money=_allowed_money(seed["facts"]))
    if not metrics["compliant"]:
        logger.info("丢弃不合规样本（%s）：%s", seed["category"], metrics)
        return None
    return {
        "category": seed["category"],
        "messages": [
            {"role": "system", "content": DISTILLED_SYSTEM},
            {"role": "user", "content": user},
            {"role": "assistant", "content": assistant},
        ],
    }


def generate_dataset(per_seed: int = 4, temperature: float = 1.0) -> list[dict]:
    """生成整个数据集。

    Args:
        per_seed: 每个种子生成多少条。
        temperature: 采样温度（要高一些才有措辞多样性）。

    Returns:
        list[dict]: 样本列表。
    """
    llm = build_llm(temperature=temperature, max_tokens=400)
    samples: list[dict] = []
    for seed in SEEDS:
        got = 0
        attempts = 0
        while got < per_seed and attempts < per_seed * 3:
            attempts += 1
            sample = generate_sample(seed, llm, variant=attempts)
            if sample is None:
                continue
            samples.append(sample)
            got += 1
        logger.info("种子「%s」生成 %d 条", seed["category"], got)
    random.shuffle(samples)
    return samples


def main() -> None:
    """命令行入口。"""
    parser = argparse.ArgumentParser(description="合成微调数据")
    parser.add_argument("--per-seed", type=int, default=4, help="每个种子生成条数")
    parser.add_argument("--out", default="finetune_data/raw.jsonl", help="输出文件")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    samples = generate_dataset(per_seed=args.per_seed)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as fh:
        for sample in samples:
            fh.write(json.dumps(sample, ensure_ascii=False) + "\n")
    print(f"[synth] 生成 {len(samples)} 条合规样本 -> {out_path}")


if __name__ == "__main__":
    main()
