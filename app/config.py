"""应用配置：全部从环境变量 / .env 读取，不在代码里硬编码任何密钥或地址。"""

from functools import lru_cache

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 连接串里出现这些占位符说明用户还没填真实值，直接失败得清楚一点
PLACEHOLDER_MARKERS = ("CHANGE_ME", "your-password", "xxxxx")


class Settings(BaseSettings):
    """全局配置项。环境变量名不区分大小写。"""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "toy-retail-sales-agent"
    debug: bool = False

    # ---------- 大模型（阿里云百炼 OpenAI 兼容端点）----------
    dashscope_api_key: str = ""
    dashscope_base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    chat_model: str = "qwen-plus"
    embedding_model: str = "text-embedding-v3"
    embedding_dim: int = 1024

    # ---------- 数据库 ----------
    # 必填、不给默认值：仓库里不出现任何数据库口令。
    # 本地一律用 127.0.0.1：Windows 上 localhost 会先解析 IPv6(::1)，
    # 而 compose 只绑 127.0.0.1，实测每次新建连接要卡 130 秒才回落。
    database_url: str
    # LangGraph 检查点用 psycopg 原生连接串（不带 +psycopg）
    checkpoint_database_url: str

    @field_validator("database_url", "checkpoint_database_url")
    @classmethod
    def _must_be_real(cls, value: str, info) -> str:
        """连接串必须显式提供，且不能还是占位符。"""
        text = (value or "").strip()
        if not text:
            raise ValueError(
                f"{info.field_name} 必须通过环境变量或 .env 提供（示例见 .env.example）"
            )
        for marker in PLACEHOLDER_MARKERS:
            if marker.lower() in text.lower():
                raise ValueError(
                    f"{info.field_name} 仍是占位符（{marker}），请填入真实值"
                )
        return text

    # ---------- 向量库 ----------
    # milvus：真实向量库；memory：CI 与单元测试（不依赖 Milvus 容器）
    vector_store: str = "milvus"
    milvus_uri: str = "http://127.0.0.1:19530"
    milvus_collection: str = "toy_kb"

    # ---------- 服务 ----------
    # 默认只绑本机：容器里由 compose 显式设 APP_HOST=0.0.0.0，
    # 避免把服务默认暴露到所有网卡（bandit B104 会拦 0.0.0.0）
    app_host: str = "127.0.0.1"
    app_port: int = 8000
    # CORS 白名单（逗号分隔）。生产由 nginx 同源反代，这里只放开发端口，
    # 不使用通配符（semgrep 会拦 wildcard-cors）
    cors_origins: str = (
        "http://localhost:5173,http://127.0.0.1:5173,"
        "http://localhost:8080,http://127.0.0.1:8080"
    )
    # 成本护栏（对应需求 NFR-02）
    agent_max_steps: int = 6
    agent_max_tokens: int = 700
    agent_temperature: float = 0.2
    # 路由 Agent 兜底：规则无法判定时是否用一次小调用做意图分类
    router_llm_fallback: bool = True
    # 长期记忆：规则未命中时是否用一次 LLM 结构化抽取
    memory_llm_extract: bool = True

    # ---------- 成本核算（元 / 千 token，qwen-plus 参考单价）----------
    price_in_per_1k: float = 0.0008
    price_out_per_1k: float = 0.002

    # ---------- 微调 ----------
    # 实测：qwen-turbo-lora / qwen-plus 等商用模型名已不支持微调（400 或 403），
    # 当前可微调的是开源基座（qwen3-8b、qwen2.5-7b-instruct）。
    finetune_base_model: str = "qwen3-8b"
    finetune_api_url: str = "https://dashscope.aliyuncs.com/api/v1/fine-tunes"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """返回单例配置（lru_cache 保证整个进程只解析一次 .env）。"""
    return Settings()


settings = get_settings()
