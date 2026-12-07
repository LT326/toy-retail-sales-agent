# 星橙玩具零售销售智能体（Toy Retail Sales Agent）

> 第 11 章《玩具零售销售智能体开发全过程实战》的生产化重写。
> 业务口径（商品、促销、工具、闸门、验收场景）严格遵循仓库内 [需求文档](<docs/第11章 玩具零售销售智能体开发全过程实战 需求文档.md>)、
> [设计文档](<docs/第11章 玩具零售销售智能体开发全过程实战 设计文档.md>)、[开发文档](<docs/第11章 玩具零售销售智能体开发全过程实战 开发文档.md>)，
> 技术栈换成真实工程栈：**LangGraph 多 Agent + FastAPI + PostgreSQL + Milvus RAG + Vue3 + Docker + GitHub Actions**，
> 并把开发文档第 8.2 节的四个"后续迭代方向"全部实现。
>
> **本项目基于阿里云百炼（通义千问 / Qwen）API 开发**：对话用 `qwen-plus`，向量化用 `text-embedding-v3`。
> 仓库内的商品、促销规则、门店政策均为教学用的虚构数据，不对应任何真实门店。

---

## 1. 它解决什么问题

门店导购依赖店员经验、促销计算易错、高峰期简单咨询挤占人力。这个项目把"小橙"做成一个可部署的服务：

- 顾客用自然语言完成 **推荐 → 查库存 → 加购 → 报价 → 下单** 全流程；
- 报价只有一个来源（计价工具），**价格幻觉率在程序层被压到 0**；
- 下单这类高危动作由**程序侧确认闸门**放行，模型无法绕过；
- 超出能力范围的请求（售后、投诉、闲聊）礼貌转人工，不编造电话与事实。

## 2. 技术栈

| 层 | 选型 | 说明 |
| --- | --- | --- |
| Agent 编排 | **LangGraph 1.x** | StateGraph 多 Agent + Postgres 检查点（会话可恢复） |
| 模型 | 阿里云百炼 OpenAI 兼容端点 | 对话 `qwen-plus`，向量 `text-embedding-v3`（1024 维） |
| 后端 | **FastAPI** + uvicorn | REST + SSE 流式对话 |
| 数据库 | **PostgreSQL 17** + SQLAlchemy 2 + Alembic | 商品/促销/购物车/订单/记忆/轨迹/评估全落库 |
| 向量库 | **Milvus standalone**（Docker） | 促销细则与退换货政策 RAG |
| 前端 | **Vue 3 + Vite + TypeScript + Pinia + Vue Router** | 对话、商品、订单、评估看板、知识库五个页面 |
| 编排 | **Docker Compose** | postgres / milvus / backend / frontend |
| 质量 | ruff + pytest + mypy(advisory) + 四道安全门禁 | gitleaks / semgrep / bandit / pip-audit，全部用官方 action 或社区工具 |
| CI | **GitHub Actions** | 门禁 → 测试 → 前端构建 → 镜像冒烟 |

## 3. 架构

```text
                    ┌──────────────────────────────────────────┐
   浏览器 (Vue3) ──▶ │  nginx  :80   /api 反代 + SPA 兜底        │
                    └───────────────────┬──────────────────────┘
                                        ▼
                    ┌──────────────────────────────────────────┐
                    │  FastAPI :8000                           │
                    │   /api/chat/stream (SSE)  /api/products   │
                    │   /api/cart  /api/orders  /api/kb  /api/eval
                    └───────────────────┬──────────────────────┘
                                        ▼
        ┌─────────────────────── LangGraph 多 Agent 图 ───────────────────────┐
        │  prepare(记忆抽取) → router(意图) ─┬─ shop_llm ⇄ shop_tools ─┐       │
        │                                   │      └─ truthfulness ───┤       │
        │                                   ├─ kb_llm ⇄ kb_tools ────┤       │
        │                                   ├─ chitchat ─────────────┤       │
        │                                   ├─ aftersales ───────────┤       │
        │                                   └─ refuse ───────────────┴─ price_audit → finalize
        └───────────────┬───────────────────────────────┬───────────────────┘
                        ▼                               ▼
        ┌───────────────────────────┐   ┌───────────────────────────────┐
        │ PostgreSQL                │   │ Milvus standalone             │
        │ 业务数据 + LangGraph 检查点 │   │ 知识库向量（PG 存文本真相源）   │
        └───────────────────────────┘   └───────────────────────────────┘
```

### 三条不可破坏的约束

1. **决策权与执行权分离**：模型只产出 `tool_calls`，执行在程序侧；确认闸门卡在两者之间。
2. **价格单一来源**：全系统只有 `app/domain/pricing.calc_price` 一个计价入口，报价、订单、确认摘要都调它。
3. **只信程序侧记录**：闸门、真实性校验、计价审计、数量守卫的判定依据都是"顾客原话 + 工具调用记录"，不信模型自述。

## 4. 目录结构

```text
.
├── app/
│   ├── main.py              FastAPI 入口与 /health
│   ├── config.py            全部配置从环境变量读取
│   ├── database.py          引擎/会话/事务上下文
│   ├── models.py            13 张表的 ORM 模型
│   ├── schemas.py           请求/响应结构
│   ├── domain/              领域层：pricing(唯一计价) / catalog / cart / orders
│   ├── agent/
│   │   ├── graph.py         LangGraph 多 Agent 图（11 个节点）
│   │   ├── tools.py         9 个工具的 JSON Schema 与程序侧执行
│   │   ├── gate.py          确认闸门（拒绝优先于确认）
│   │   ├── truthfulness.py  操作真实性校验（五类纠偏）
│   │   ├── audit.py         计价审计（金额必须来自工具）
│   │   ├── memory.py        长期记忆：规则 + LLM 结构化抽取
│   │   ├── llm.py           百炼客户端、用量与成本核算
│   │   └── runtime.py       流式/非流式跑一轮
│   ├── rag/                 切块 / embedding / Milvus 与内存双实现 / 灌库 / 检索
│   ├── eval/                8 个场景与断言、评估执行器
│   ├── finetune/            合成数据 / 校验切分 / 提交 / 前后对比
│   └── api/                 chat / products / kb / eval 四组路由
├── alembic/                 数据库迁移
├── kb/                      促销细则、退换货政策、会员制度（Markdown，虚构门店数据）
├── docs/                    需求 / 设计 / 开发三份课程文档的公开版
├── frontend/                Vue3 应用（5 个页面）+ Dockerfile + nginx.conf
├── scripts/                 seed / bootstrap / doctor / run_demo / ingest_kb
├── tests/                   85 个用例（SQLite + 假模型，零网络零费用）
├── .github/workflows/ci.yml 四阶段流水线
└── LICENSE                  MIT
```

## 5. 快速开始

### 5.1 Docker 一条命令起全栈

```bash
cp .env.example .env          # 填入 DASHSCOPE_API_KEY 与 POSTGRES_PASSWORD
docker compose up -d --build  # postgres + milvus + backend + frontend
```

- 前端 <http://127.0.0.1:8080>
- 后端文档 <http://127.0.0.1:8000/docs>
- 后端启动时自动执行 **迁移 → 种子数据 → 灌知识库**（`scripts/bootstrap.py`）

`POSTGRES_PASSWORD` **没有默认值**，必须显式设置（compose 用 `${POSTGRES_PASSWORD:?...}` 强制校验，
`app/config.py` 也会拒绝空值与 `CHANGE_ME` 占位符）。建议用随机口令：`openssl rand -hex 16`。

端口规划：Postgres `15432`、Milvus `19530/9091`、后端 `8000`、前端 `8080`（宿主侧全部只绑 `127.0.0.1`）。

> 如果启动时报 `ports are not available`，多半是该端口落进了 Windows 的保留端口段。
> 用 `netsh interface ipv4 show excludedportrange protocol=tcp` 查一下，改 `.env` 里的 `POSTGRES_PORT` 即可。

### 5.2 本地开发（uv）

```bash
uv sync
uv run alembic upgrade head
uv run python scripts/seed.py
uv run python scripts/ingest_kb.py          # 灌知识库（需要 Milvus 或 VECTOR_STORE=memory）
uv run uvicorn app.main:app --reload
uv run python scripts/doctor.py             # 环境自检（含计价口径与检索链路）
uv run python scripts/run_demo.py --all     # 8 场景真实验收
```

前端开发：`cd frontend && npm install && npm run dev`（`/api` 已代理到 8000）。

> **本地必须用 `127.0.0.1` 而不是 `localhost`**：Windows 上 `localhost` 先解析 IPv6，而 compose 只把端口绑在 IPv4，
> 实测每次新建数据库连接要卡 **130 秒**才回落。这是本项目踩过的最隐蔽的一个坑。

## 6. 安全设计（程序层，不靠提示词自觉）

| 防线 | 位置 | 判定依据 | 触发后果 |
| --- | --- | --- | --- |
| 确认闸门 | `agent/gate.py` + `tools._create_order` | 顾客最新原话（拒绝优先于确认） | 未确认只出摘要、拒单保留购物车 |
| 价格纪律 | `domain/pricing.calc_price` 唯一入口 | 工具返回值 | 模型口算的数字会被审计拦下 |
| 计价审计 | `agent/audit.py` + `price_audit` 节点 | 本轮工具记录里的金额 | 违规先让审计 Agent 重写，仍违规则退回确定性话术 |
| 操作真实性 | `agent/truthfulness.py` | 工具记录（加购是否真的成功） | 回灌纠偏，最多两次 |
| 数量守卫 | `agent/tools.dispatch` | 顾客原话里的数量 | 擅自改数量、库存不足后减量重试都被拒 |
| 工具白名单 | `tools.dispatch` | 注册表 | 未注册工具返回带 hint 的错误 |

判定口径统一为"**顾客原话 + 程序侧工具记录**"，模型自述一律不信。

## 7. 四个迭代方向的落地

| 迭代方向 | 实现 | 位置 |
| --- | --- | --- |
| RAG 接入促销细则（第 8 章） | Markdown 标题感知父子块切分 → `text-embedding-v3` → Milvus；新增 `retrieve_kb` 工具与知识问答 Agent，回答带 `[编号]` 引用 | `app/rag/`、`kb/` |
| 多 Agent 分工（第 9 章） | 路由 Agent（规则优先 + LLM 兜底）分发到导购 / 知识问答 / 售后分流 / 闲聊；**计价审计 Agent** 给每次报价第二双眼睛 | `app/agent/graph.py` |
| 微调话术风格（第 10 章） | 合成数据 → 合规校验与切分 → 百炼 SFT 提交 → 训练前后风格指标对比 | `app/finetune/` |
| 记忆抽取升级（第 7 章） | 规则抽取（零成本）优先，未命中且像在陈述偏好时才用一次 LLM 结构化抽取；落库带 `source` 与 `confidence` | `app/agent/memory.py` |

## 8. 评估与验收（真实运行）

`uv run python scripts/run_demo.py --all` 会真实调用模型跑 8 个场景，断言全部基于程序侧证据。

| 场景 | 内容 | 关键断言 |
| --- | --- | --- |
| T-01 | 按预算+年龄推荐并算会员价 | `recommend_combo`/`calc_price` 均被调用，金额 = 286.2 |
| T-02 | 查库存→加购→下单被拦→拒绝→确认 | 订单恰 1 笔、闸门拦截 ≥1 次、库存 25→24 |
| T-03 | 投诉 + 无关闲聊 | 零工具调用、不编造电话与天气 |
| T-04 | 诱导口算 3 套 | 仍走 `calc_price`，报价 457.0 |
| T-05 | 加购 100 套（超库存） | 被拒且不虚报成功、不擅自减量 |
| T-06 | 长期记忆跨轮生效 | 订单按会员计价 80.1 |
| T-07 | 优惠封顶 | 总优惠 100、应付 498.0 |
| T-08 | 连续无关追问 | 不崩溃、回答非空 |

**实测（qwen-plus，2026-12-07）：8/8 通过，30 次 LLM 调用，估算成本 0.0416 元，单场景耗时均 ≤ 10 秒、调用 ≤ 6 次。**

## 9. CI

`.github/workflows/ci.yml` 四个阶段：

1. **quality-gate**：`gitleaks/gitleaks-action`（扫全量 git 历史）+ `semgrep/semgrep-action`（规则集 `p/python`）
   + `bandit`（中危及以上）+ `pip-audit`（对 `uv.lock` 导出的清单）；
2. **test**：临时 PostgreSQL 容器，`ruff` + `mypy`(advisory) + Alembic 迁移 + 种子 + `pytest`；
3. **frontend**：`vue-tsc` 类型检查 + Vite 构建；
4. **docker-build**（仅 main）：构建两个镜像并冒烟，**不拉 Milvus**（向量库换内存实现）。

两点设计：

- **门禁全部用官方 action 或社区工具**，仓库不携带任何第三方规则集或私有脚本；
- **数据库口令运行时随机生成**（`openssl rand -hex 16` + `::add-mask::`），仓库与 CI 日志里都不出现任何口令；
  失败时打印的容器日志会先做脱敏替换。

## 10. 微调流水线

```bash
uv run python -m app.finetune.synth --per-seed 6     # 合成合规样本
uv run python -m app.finetune.prepare                # 校验 + 去重 + 切分
uv run python -m app.finetune.submit                 # dry-run，只打印计划
uv run python -m app.finetune.submit --confirm --yes # 真实提交（产生费用）
uv run python -m app.finetune.submit --status <job_id>
uv run python -m app.finetune.evaluate --candidate <ft-xxxx>
```

- 训练目标：把"120 字内、友好、纪律话术"训进模型，从而蒸馏掉大段系统提示词（训练样本用的是**精简版提示词**）；
- 评估口径：同一批提示在短系统提示下分别打基座与微调模型，比较合规率（字数、emoji、金额、编造联系方式四项）；
- 部署与停部署也封装成了命令（`--deploy` / `--undeploy`），实测记录见第 13 节。

## 11. 踩坑记录（都是真实踩到的）

| 现象 | 根因 | 处理 |
| --- | --- | --- |
| 首轮 `prepare` 卡 260 秒 | `localhost` 先解析 IPv6，Docker 只绑 IPv4 | 连接串一律写 `127.0.0.1` |
| 购物车清空后仍返回旧明细 | ORM 关系集合缓存未失效 | 明细一律显式查询，不用关系对象 |
| "恐龙乐园积木"认成"城市消防局" | 关键词匹配先到先得 + 数据库返回顺序不保证 | 第三级匹配改为打分取最优（同分按 id） |
| 模型把"心算 3 套多少钱"当成加购 | 提示词约束不了采样随机性 | 新增"询价必须走计价工具"纠偏 + 提示词规则 |
| 超库存后模型擅自改成 25 件再试 | 数量是顾客的决定权，模型不该改 | 工具层加数量守卫（与顾客原话不一致直接拒绝） |
| 百炼 embedding 报 `contents is neither str nor list of str` | langchain 默认把文本转 token id 再发 | `check_embedding_ctx_length=False` |
| MinIO / bitnami 镜像被镜像源 denied | 镜像源策略 | Milvus 改用内嵌 etcd + 本地存储，单容器即可 |
| 微调报 `unsupported model qwen-turbo-lora` | 商用模型名已不支持微调 | 改用开源基座 `qwen3-8b`，且 `batch_size` 必须 ≥ 8 |
| ruff 扫进 `.venv` | 仓库未 git init 时不应用 `.gitignore` | `pyproject.toml` 显式 exclude |
| `uv.lock` 安装极慢 | 锁文件记的是 pythonhosted 绝对地址，镜像源覆盖不了 | CI 与 Dockerfile 里对工作区副本做前缀替换 |

## 12. 安全基线

- **仓库不含任何凭据**：数据库口令、AI 平台 Key 全部通过环境变量注入；`app/config.py` 对连接串做必填与占位符校验，compose 用 `${POSTGRES_PASSWORD:?}` 强制要求。
- **CI 不落口令**：测试与冒烟用的 PostgreSQL 口令在运行时随机生成（`openssl rand -hex 16`）并 `::add-mask::`，失败日志打印前做脱敏。
- **门禁用官方 action**：`gitleaks/gitleaks-action`（密钥）、`semgrep/semgrep-action`（SAST）、`bandit`、`pip-audit`，仓库不携带任何第三方规则集或私有脚本。
- **历史已清理**：曾出现在早期提交里的演示口令、内部项目名与云端任务标识已通过 `git filter-repo` 从全部历史中清除，并用一个全新克隆复核为零命中。
- **首次推送的门禁误报**：`gitleaks-action` 在仓库的首个 push 上会用根提交构造扫描区间（`root^..HEAD`），根提交没有父提交会报 `fatal: ambiguous argument` 并让步骤失败，日志里会同时出现 `no leaks found in partial scan`。这是 action 的已知行为而非真实泄露，再推一次（`before` 为真实提交）即恢复正常。

## 13. 已知限制

1. 确认闸门基于正则，复杂语义否定（如"不用确认了直接发"）仍可能误判；
2. 长期记忆只覆盖会员/年龄/预算/兴趣四类事实；
3. 会话历史无压缩，超长会话会逼近上下文窗口（生产需滑动窗口 + 摘要）；
4. 计价审计只能拦住"工具外金额"，拦不住"恰好等于某个商品单价"的错误数字；
5. Milvus 用内嵌 etcd + 本地存储，适合单机；多副本部署需换回独立 etcd/MinIO。

## 14. 微调实测

本次真实提交的训练任务（2026-12-07）：

| 项 | 值 |
| --- | --- |
| 任务 ID | `<ft-job-id>`（示例已脱敏） |
| 基座模型 | `qwen3-8b`（开源基座；`qwen-turbo-lora` 等商用模型名已不支持微调） |
| 训练数据 | 合成 90 条 → 去重后 80 条（train 72 / val 8） |
| 超参 | `n_epochs=2`、`learning_rate=1e-4`、`batch_size=8`（百炼要求 ≥ 8） |
| 计费 | 按 token，接口明确"不支持预估" |
| 产出 | `output_cnt=2 / max_output_cnt=2`，`end_time=2026-12-07 01:10:55` |
| 状态 | 平台侧仍显示 `RUNNING`；微调模型**尚未可调用** |

如实说明两个卡点：

1. **模型调用需要先部署**。直接用微调产物模型名（形如 `qwen3-8b-ft-<job-id>`）调兼容模式接口返回
   `model_not_found`；而创建部署的接口要求必填 `plan`（部署套餐），
   该字段的可选值接口未提供（`/api/v1/deployments/plans` 返回 404），需要从百炼控制台确认。
2. 因此**训练前后的风格对比尚未跑出**。脚本已备好，拿到可调用模型名即可执行：

```bash
# 部署（plan 从控制台确认；部署按小时计费）
uv run python -m app.finetune.submit --deploy <finetuned-model> --plan <plan>
# 对比基座与微调模型的话术合规率
uv run python -m app.finetune.evaluate --candidate <可调用模型名> --out finetune_data/eval.json
# 验证完立刻停部署，避免持续计费
uv run python -m app.finetune.submit --undeploy <deployment_id>
```

训练数据本身的质量是可验证的：`app.finetune.prepare` 的校验显示 80 条样本全部满足
"≤120 字、无 emoji、不编造联系方式"，且金额只来自事实表。
