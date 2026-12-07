"""add sales_count to products

Revision ID: b7f3c1a94d20
Revises: d6d0251a519b
Create Date: 2026-12-07 18:20:00.000000

为什么要加：顾客会问"你们店卖的最火的一款礼物是什么"，而商品表原先没有任何
销量/热度字段，模型只能拿"礼物"当关键词硬搜，搜不到就回一句"暂未检索到含礼物
关键词的商品"。加上 sales_count 后，热销查询（get_bestsellers）有了真实数据依据。
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b7f3c1a94d20"
down_revision: str | None = "d6d0251a519b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # 已有行先给 0，随后由 scripts/seed.py 幂等写入真实销量
    op.add_column(
        "products",
        sa.Column(
            "sales_count", sa.Integer(), nullable=False, server_default="0"
        ),
    )


def downgrade() -> None:
    op.drop_column("products", "sales_count")
