"""根级 conftest：把项目根目录放进 sys.path，并给单测提供最小环境变量。

为什么在这里设环境变量：
    app.config 的数据库连接串是必填项（仓库里不放任何口令），
    而 app.config 在被 import 时就会实例化 Settings。
    pytest 会先加载根 conftest，再导入测试模块，所以在这里兜底最稳妥。
    单测本身用 SQLite 内存库（见 tests/conftest.py），这里的值只是为了让
    Settings 能构造成功，不会真的去连库。
"""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")
os.environ.setdefault(
    "CHECKPOINT_DATABASE_URL", "postgresql://toy:unused@127.0.0.1:5432/toy_retail"
)
os.environ.setdefault("VECTOR_STORE", "memory")
