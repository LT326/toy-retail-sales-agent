"""根级 conftest：把项目根目录放进 sys.path，让 tests/ 能直接 import app 与 scripts。"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
