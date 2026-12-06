"""种子数据：13 个商品 + 4 条促销规则（数据口径与第 11 章 domain.py 完全一致）。

用法：
    uv run python scripts/seed.py            # 幂等写入（已存在则更新）
    uv run python scripts/seed.py --reset    # 先清空商品/规则再写入
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models import Product, PromotionRule  # noqa: E402

PRODUCTS = [
    ("P001", "星橙积木·恐龙乐园", "积木", 4, 8, 169.0, 25,
     ["积木", "恐龙", "动物", "拼装"],
     "215 颗颗粒拼装恐龙主题乐园，含霸王龙、三角龙与火山场景。"),
    ("P002", "星橙积木·太空空间站", "积木", 6, 12, 299.0, 18,
     ["积木", "太空", "航天", "拼装"],
     "428 颗颗粒的空间站模型，含可分离返回舱与太阳能板。"),
    ("P003", "星橙积木·城市消防局", "积木", 5, 10, 239.0, 12,
     ["积木", "消防", "城市", "拼装"],
     "双层消防局场景，含升降云梯车与消防犬。"),
    ("P004", "抱抱熊毛绒公仔", "毛绒", 0, 3, 89.0, 40,
     ["毛绒", "熊", "公仔", "动物", "安抚"],
     "A 类面料短毛绒泰迪熊，40cm，可机洗，婴幼儿安抚伴侣。"),
    ("P005", "电动小火车轨道套装", "电动", 3, 6, 199.0, 15,
     ["火车", "轨道", "电动", "动物"],
     "电动火车头带动 3 节车厢，含 28 块拼接轨道与动物站台。"),
    ("P006", "儿童磁性双面画板", "益智", 3, 8, 79.0, 50,
     ["画板", "画画", "绘画", "磁性"],
     "磁性双面设计（黑板+白板），附水彩笔、磁贴与板擦。"),
    ("P007", "磁力片·彩虹城堡 100 件", "益智", 3, 8, 129.0, 30,
     ["磁力片", "拼搭", "城堡", "彩虹"],
     "100 件彩窗磁力片，可搭城堡与立体几何，磁力安全认证。"),
    ("P008", "遥控越野车·闪电号", "遥控", 6, 12, 189.0, 20,
     ["遥控", "汽车", "车", "越野"],
     "1:16 四驱遥控越野车，2.4G 频率可多车同玩，续航 40 分钟。"),
    ("P009", "科学实验套装·小小化学家", "科教", 8, 14, 159.0, 22,
     ["科学", "实验", "化学", "steam"],
     "30 个安全小实验：火山喷发、彩虹雨、隐形墨水，附实验手册。"),
    ("P010", "世界地图拼图 500 片", "益智", 6, 12, 49.0, 60,
     ["拼图", "地图", "地理"],
     "500 片世界地图拼图，附中文对照图鉴，成品 52x38cm。"),
    ("P011", "婴儿摇铃布书礼盒", "婴幼", 0, 1, 69.0, 35,
     ["摇铃", "布书", "婴儿", "礼盒"],
     "摇铃+尾巴布书+牙胶三件礼盒，食品级硅胶，可高温消毒。"),
    ("P012", "甜甜屋换装娃娃", "娃娃", 3, 8, 119.0, 26,
     ["娃娃", "换装", "公主", "过家家"],
     "28cm 甜美娃娃含 3 套换装与甜甜屋小家具。"),
    ("P013", "木制切切乐·水果篇", "早教", 1, 3, 59.0, 45,
     ["木制", "切切乐", "水果", "过家家", "动物"],
     "12 种木制水果蔬菜，魔术贴可切，锻炼手眼协调。"),
]

RULES = [
    ("MEMBER_DISCOUNT", 0.9, "会员 9 折（对满减后金额生效）"),
    ("FULL_REDUCTION_THRESHOLD", 300, "满减门槛（元）"),
    ("FULL_REDUCTION_OFF", 50, "满减金额（元）"),
    ("DISCOUNT_CAP", 100.0, "单笔订单优惠总额上限（元）"),
]


def seed(reset: bool = False) -> None:
    """写入商品与促销规则。"""
    db = SessionLocal()
    try:
        if reset:
            db.query(Product).delete()
            db.query(PromotionRule).delete()
            db.commit()
            print("[seed] 已清空 products / promotion_rules")

        for pid, name, cat, amin, amax, price, stock, kw, desc in PRODUCTS:
            row = db.query(Product).filter(Product.id == pid).first()
            if row is None:
                row = Product(id=pid)
                db.add(row)
            row.name = name
            row.category = cat
            row.age_min = amin
            row.age_max = amax
            row.price = price
            row.stock = stock
            row.keywords = kw
            row.description = desc

        for code, value, desc in RULES:
            row = db.query(PromotionRule).filter(PromotionRule.code == code).first()
            if row is None:
                row = PromotionRule(code=code)
                db.add(row)
            row.value = value
            row.description = desc
            row.active = True

        db.commit()
        print(f"[seed] 商品 {len(PRODUCTS)} 个、促销规则 {len(RULES)} 条已就绪")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="写入种子数据")
    parser.add_argument("--reset", action="store_true", help="先清空再写入")
    args = parser.parse_args()
    seed(reset=args.reset)
