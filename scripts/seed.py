"""种子数据：30 个商品 + 4 条促销规则。

数据口径：
1. P001~P013 与第 11 章 domain.py 完全一致（名称、品类、年龄、价格、库存、关键词），
   评估场景 T-01~T-08 的金额断言（286.2 / 457.0 / 80.1 / 498.0）依赖它们，不允许改动；
2. P014~P030 补齐礼盒、桌游、户外、乐器、手工等分类与价格带，让"礼物""玩具"这类
   泛词提问有货可查；
3. sales_count 是热销查询（get_bestsellers）的唯一依据：数值全部互不相同、
   从 210 到 4860 呈长尾分布，全场与"礼物"标签的 Top1 都是 P014（4860），
   因此"最火"的答案稳定可复现。

两条硬约束（改动数据前务必确认，否则会打破既有验收口径）：
- 除 P001 外，任何商品的名称/品类/关键词都不得出现"恐龙"（检索唯一性断言）；
- 新增商品不得同时满足「年龄段覆盖 4 岁」且「价格 <= 200」且关键词含"动物"，
  否则会挤掉 T-01 推荐的 恐龙乐园 + 电动小火车轨道套装（会员价 286.2）。

用法：
    uv run python scripts/seed.py            # 幂等写入（已存在则更新）
    uv run python scripts/seed.py --reset    # 先清空商品/规则再写入
"""

import argparse
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.database import SessionLocal  # noqa: E402
from app.models import Product, PromotionRule  # noqa: E402

# 值类型混杂（str/int/float/list），显式标成 Any，避免 mypy 把每个字段推断成 object
PRODUCTS: list[dict[str, Any]] = [
    # ---------------- P001~P013：第 11 章原始数据 ----------------
    {
        "id": "P001", "name": "星橙积木·恐龙乐园", "category": "积木",
        "age_min": 4, "age_max": 8, "price": 169.0, "stock": 25, "sales_count": 2380,
        "keywords": ["积木", "恐龙", "动物", "拼装"],
        "description": "215 颗颗粒拼装恐龙主题乐园，含霸王龙、三角龙与火山场景。",
    },
    {
        "id": "P002", "name": "星橙积木·太空空间站", "category": "积木",
        "age_min": 6, "age_max": 12, "price": 299.0, "stock": 18, "sales_count": 860,
        "keywords": ["积木", "太空", "航天", "拼装"],
        "description": "428 颗颗粒的空间站模型，含可分离返回舱与太阳能板。",
    },
    {
        "id": "P003", "name": "星橙积木·城市消防局", "category": "积木",
        "age_min": 5, "age_max": 10, "price": 239.0, "stock": 12, "sales_count": 640,
        "keywords": ["积木", "消防", "城市", "拼装"],
        "description": "双层消防局场景，含升降云梯车与消防犬。",
    },
    {
        "id": "P004", "name": "抱抱熊毛绒公仔", "category": "毛绒",
        "age_min": 0, "age_max": 3, "price": 89.0, "stock": 40, "sales_count": 3120,
        "keywords": ["毛绒", "熊", "公仔", "动物", "安抚", "礼物"],
        "description": "A 类面料短毛绒泰迪熊，40cm，可机洗，婴幼儿安抚伴侣。",
    },
    {
        "id": "P005", "name": "电动小火车轨道套装", "category": "电动",
        "age_min": 3, "age_max": 6, "price": 199.0, "stock": 15, "sales_count": 1870,
        "keywords": ["火车", "轨道", "电动", "动物"],
        "description": "电动火车头带动 3 节车厢，含 28 块拼接轨道与动物站台。",
    },
    {
        "id": "P006", "name": "儿童磁性双面画板", "category": "益智",
        "age_min": 3, "age_max": 8, "price": 79.0, "stock": 50, "sales_count": 1450,
        "keywords": ["画板", "画画", "绘画", "磁性"],
        "description": "磁性双面设计（黑板+白板），附水彩笔、磁贴与板擦。",
    },
    {
        "id": "P007", "name": "磁力片·彩虹城堡 100 件", "category": "益智",
        "age_min": 3, "age_max": 8, "price": 129.0, "stock": 30, "sales_count": 1180,
        "keywords": ["磁力片", "拼搭", "城堡", "彩虹"],
        "description": "100 件彩窗磁力片，可搭城堡与立体几何，磁力安全认证。",
    },
    {
        "id": "P008", "name": "遥控越野车·闪电号", "category": "遥控",
        "age_min": 6, "age_max": 12, "price": 189.0, "stock": 20, "sales_count": 720,
        "keywords": ["遥控", "汽车", "车", "越野"],
        "description": "1:16 四驱遥控越野车，2.4G 频率可多车同玩，续航 40 分钟。",
    },
    {
        "id": "P009", "name": "科学实验套装·小小化学家", "category": "科教",
        "age_min": 8, "age_max": 14, "price": 159.0, "stock": 22, "sales_count": 530,
        "keywords": ["科学", "实验", "化学", "steam"],
        "description": "30 个安全小实验：火山喷发、彩虹雨、隐形墨水，附实验手册。",
    },
    {
        "id": "P010", "name": "世界地图拼图 500 片", "category": "益智",
        "age_min": 6, "age_max": 12, "price": 49.0, "stock": 60, "sales_count": 980,
        "keywords": ["拼图", "地图", "地理"],
        "description": "500 片世界地图拼图，附中文对照图鉴，成品 52x38cm。",
    },
    {
        "id": "P011", "name": "婴儿摇铃布书礼盒", "category": "婴幼",
        "age_min": 0, "age_max": 1, "price": 69.0, "stock": 35, "sales_count": 1260,
        "keywords": ["摇铃", "布书", "婴儿", "礼盒", "礼物"],
        "description": "摇铃+尾巴布书+牙胶三件礼盒，食品级硅胶，可高温消毒。",
    },
    {
        "id": "P012", "name": "甜甜屋换装娃娃", "category": "娃娃",
        "age_min": 3, "age_max": 8, "price": 119.0, "stock": 26, "sales_count": 890,
        "keywords": ["娃娃", "换装", "公主", "过家家"],
        "description": "28cm 甜美娃娃含 3 套换装与甜甜屋小家具。",
    },
    {
        "id": "P013", "name": "木制切切乐·水果篇", "category": "早教",
        "age_min": 1, "age_max": 3, "price": 59.0, "stock": 45, "sales_count": 1640,
        "keywords": ["木制", "切切乐", "水果", "过家家", "动物"],
        "description": "12 种木制水果蔬菜，魔术贴可切，锻炼手眼协调。",
    },
    # ---------------- P014~P030：补齐分类、标签与价格带 ----------------
    {
        "id": "P014", "name": "星橙礼盒·生日惊喜套装", "category": "礼盒",
        "age_min": 3, "age_max": 8, "price": 268.0, "stock": 20, "sales_count": 4860,
        "keywords": ["礼物", "礼盒", "生日", "套装", "男孩", "女孩"],
        "description": "积木+毛绒+拼图三件套礼盒，附生日贺卡与包装袋，全场销量第一。",
    },
    {
        "id": "P015", "name": "星橙礼盒·周岁纪念礼盒", "category": "礼盒",
        "age_min": 0, "age_max": 2, "price": 158.0, "stock": 16, "sales_count": 2150,
        "keywords": ["礼物", "礼盒", "周岁", "婴儿", "纪念"],
        "description": "摇铃、布书、爬行垫与手足印相框的周岁纪念组合。",
    },
    {
        "id": "P016", "name": "星橙礼盒·节日限定套装", "category": "礼盒",
        "age_min": 5, "age_max": 12, "price": 328.0, "stock": 12, "sales_count": 1420,
        "keywords": ["礼物", "礼盒", "节日", "限定", "套装"],
        "description": "节日限定包装，含桌游、拼图与手账本，附限定徽章。",
    },
    {
        "id": "P017", "name": "星橙积木·海洋探索号", "category": "积木",
        "age_min": 6, "age_max": 12, "price": 349.0, "stock": 14, "sales_count": 430,
        "keywords": ["积木", "海洋", "船", "拼装"],
        "description": "560 颗颗粒的科考船模型，含可开合船舱与潜水艇。",
    },
    {
        "id": "P018", "name": "桌游·小小商人", "category": "桌游",
        "age_min": 6, "age_max": 12, "price": 128.0, "stock": 30, "sales_count": 1120,
        "keywords": ["桌游", "卡牌", "策略", "家庭"],
        "description": "2-4 人模拟经营桌游，锻炼计算与谈判，附货币纸币。",
    },
    {
        "id": "P019", "name": "桌游·森林寻宝", "category": "桌游",
        "age_min": 5, "age_max": 10, "price": 168.0, "stock": 22, "sales_count": 760,
        "keywords": ["桌游", "寻宝", "合作", "家庭"],
        "description": "合作式寻宝桌游，全员协作才能通关，适合亲子共玩。",
    },
    {
        "id": "P020", "name": "户外·儿童跳绳套装", "category": "户外",
        "age_min": 6, "age_max": 12, "price": 45.0, "stock": 80, "sales_count": 1830,
        "keywords": ["户外", "跳绳", "运动", "健身"],
        "description": "竹节跳绳两用款，可调节长度，附计数器与收纳袋。",
    },
    {
        "id": "P021", "name": "户外·沙滩戏水玩具套装", "category": "户外",
        "age_min": 5, "age_max": 10, "price": 118.0, "stock": 35, "sales_count": 960,
        "keywords": ["户外", "沙滩", "戏水", "夏天"],
        "description": "含水枪、沙漏、铲子与收纳网兜，泳池与沙滩两用。",
    },
    {
        "id": "P022", "name": "乐器·八音琴木琴", "category": "乐器",
        "age_min": 1, "age_max": 3, "price": 139.0, "stock": 26, "sales_count": 1340,
        "keywords": ["乐器", "木琴", "音乐", "启蒙"],
        "description": "八音木质琴，音准校准，附两支琴槌与简谱卡片。",
    },
    {
        "id": "P023", "name": "乐器·儿童尤克里里", "category": "乐器",
        "age_min": 6, "age_max": 12, "price": 199.0, "stock": 18, "sales_count": 680,
        "keywords": ["乐器", "尤克里里", "音乐", "礼物"],
        "description": "21 寸入门尤克里里，尼龙弦不伤手，附调音器与教材。",
    },
    {
        "id": "P024", "name": "手工·彩泥创意厨房", "category": "手工",
        "age_min": 5, "age_max": 12, "price": 88.0, "stock": 40, "sales_count": 1210,
        "keywords": ["手工", "彩泥", "厨房", "过家家"],
        "description": "24 色无毒彩泥配厨房模具，可反复塑形，附收纳盒。",
    },
    {
        "id": "P025", "name": "手工·串珠手链套装", "category": "手工",
        "age_min": 6, "age_max": 12, "price": 68.0, "stock": 45, "sales_count": 1570,
        "keywords": ["手工", "串珠", "手链", "女孩", "礼物"],
        "description": "300 颗彩珠与 12 款配件，可做手链与挂饰，附说明书。",
    },
    {
        "id": "P026", "name": "科教·天文望远镜入门款", "category": "科教",
        "age_min": 8, "age_max": 14, "price": 399.0, "stock": 9, "sales_count": 320,
        "keywords": ["科学", "天文", "望远镜", "礼物"],
        "description": "70mm 口径折射望远镜，含三脚架与星图，可观测月面。",
    },
    {
        "id": "P027", "name": "科教·编程机器人入门套件", "category": "科教",
        "age_min": 8, "age_max": 14, "price": 459.0, "stock": 7, "sales_count": 210,
        "keywords": ["科学", "编程", "机器人", "steam"],
        "description": "图形化编程机器人，含 20 个传感器与 15 课时教程。",
    },
    {
        "id": "P028", "name": "毛绒·长耳兔安抚玩偶", "category": "毛绒",
        "age_min": 0, "age_max": 3, "price": 79.0, "stock": 38, "sales_count": 2040,
        "keywords": ["毛绒", "兔子", "安抚", "婴儿", "礼物"],
        "description": "35cm 长耳兔，食品级面料，可机洗，附安抚巾。",
    },
    {
        "id": "P029", "name": "娃娃·梦幻衣橱套装", "category": "娃娃",
        "age_min": 5, "age_max": 10, "price": 188.0, "stock": 17, "sales_count": 930,
        "keywords": ["娃娃", "衣橱", "换装", "女孩", "礼物"],
        "description": "含娃娃与 12 件服饰配件，衣橱可开合，附收纳格。",
    },
    {
        "id": "P030", "name": "益智·数独入门棋盘", "category": "益智",
        "age_min": 6, "age_max": 12, "price": 59.0, "stock": 55, "sales_count": 470,
        "keywords": ["益智", "数独", "逻辑", "思维"],
        "description": "木质数独棋盘，含 60 张题卡与答案卡，由易到难。",
    },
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

        for item in PRODUCTS:
            row = db.query(Product).filter(Product.id == item["id"]).first()
            if row is None:
                row = Product(id=item["id"])
                db.add(row)
            row.name = item["name"]
            row.category = item["category"]
            row.age_min = item["age_min"]
            row.age_max = item["age_max"]
            row.price = item["price"]
            row.stock = item["stock"]
            row.sales_count = item["sales_count"]
            row.keywords = item["keywords"]
            row.description = item["description"]

        for code, value, desc in RULES:
            rule = db.query(PromotionRule).filter(PromotionRule.code == code).first()
            if rule is None:
                rule = PromotionRule(code=code)
                db.add(rule)
            rule.value = value
            rule.description = desc
            rule.active = True

        db.commit()
        print(f"[seed] 商品 {len(PRODUCTS)} 个、促销规则 {len(RULES)} 条已就绪")
    finally:
        db.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="写入种子数据")
    parser.add_argument("--reset", action="store_true", help="先清空再写入")
    args = parser.parse_args()
    seed(reset=args.reset)
