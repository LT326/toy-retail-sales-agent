"""环境自检：配置 -> 数据库 -> 领域层 -> 向量库 -> 知识库（可选一次真实 LLM 调用）。

用法：
    uv run python scripts/doctor.py          # 离线自检，零成本
    uv run python scripts/doctor.py --llm    # 额外发一次真实对话，验证 Key 与网络
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import text  # noqa: E402

from app.config import settings  # noqa: E402
from app.database import SessionLocal  # noqa: E402
from app.domain.catalog import check_inventory, recommend_combo  # noqa: E402
from app.domain.pricing import calc_price  # noqa: E402
from app.models import KbChunk, Product, PromotionRule  # noqa: E402

OK = "[OK]"
BAD = "[FAIL]"


def main() -> int:
    """逐项自检并打印结论。"""
    parser = argparse.ArgumentParser(description="环境自检")
    parser.add_argument("--llm", action="store_true", help="发一次真实对话（产生费用）")
    args = parser.parse_args()

    failures = 0

    # 1) 配置
    key = settings.dashscope_api_key
    masked = f"{key[:5]}****{key[-4:]}" if len(key) > 9 else "(未配置)"
    print(f"{OK if key else BAD} 配置：API Key {masked}，模型 {settings.chat_model}")
    failures += 0 if key else 1

    # 2) 数据库
    db = SessionLocal()
    try:
        db.execute(text("select 1"))
        products = db.query(Product).count()
        rules = db.query(PromotionRule).count()
        chunks = db.query(KbChunk).count()
        print(f"{OK} 数据库连通：商品 {products}、促销规则 {rules}、知识块 {chunks}")
        if products == 0:
            print(f"{BAD} 商品表为空，请先运行 scripts/seed.py")
            failures += 1
    except Exception as exc:
        print(f"{BAD} 数据库不可用：{exc}")
        return 1

    # 3) 领域层口径（与第 11 章文档一致）
    try:
        total = calc_price(
            db,
            [{"name": "电动小火车轨道套装", "qty": 1}, {"name": "恐龙乐园", "qty": 1}],
            member=True,
        )["final_total"]
        expect = 286.2
        flag = OK if abs(total - expect) < 0.01 else BAD
        print(f"{flag} 计价口径：368 元会员价 = {total}（应为 {expect}）")
        failures += 0 if flag == OK else 1

        combos = recommend_combo(db, "4", 200, "动物")["combos"]
        names = [c["items"] for c in combos]
        print(f"{OK} 推荐组合：{names}")
        inv = check_inventory(db, "恐龙乐园积木", 1)
        print(f"{OK} 库存查询：{inv}")
    except Exception as exc:
        print(f"{BAD} 领域层异常：{exc}")
        failures += 1
    finally:
        db.close()

    # 4) 向量库与检索链路
    try:
        from app.rag.search import retrieve
        from app.rag.store import get_vector_store

        store = get_vector_store()
        print(f"{OK} 向量库：{type(store).__name__}")
        db = SessionLocal()
        try:
            hits = retrieve(db, "退换货要几天", top_k=2)
        finally:
            db.close()
        if hits.get("error"):
            print(f"{BAD} 检索失败：{hits['error']}")
            failures += 1
        elif hits.get("count", 0) == 0:
            print(f"{BAD} 检索无命中（知识库可能还没灌）")
            failures += 1
        else:
            top = hits["hits"][0]
            print(f"{OK} 检索命中：《{top['doc_title']}》 score={top['score']}")
    except Exception as exc:
        print(f"{BAD} 向量库不可用：{exc}")
        failures += 1

    # 5) 可选：真实 LLM 调用
    if args.llm:
        try:
            from app.agent.llm import build_llm

            resp = build_llm(max_tokens=60).invoke("用一句话介绍什么是 AI Agent")
            print(f"{OK} 模型调用：{(resp.content or '')[:60]}")
        except Exception as exc:
            print(f"{BAD} 模型调用失败：{exc}")
            failures += 1

    print("-" * 50)
    print("自检结论：" + ("全部通过" if failures == 0 else f"{failures} 项失败"))
    return 0 if failures == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
