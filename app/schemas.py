"""请求/响应结构（Pydantic v2）。"""

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    """对话请求。"""

    user_id: str = Field(default="demo_customer", description="顾客标识")
    session_id: str = Field(default="", description="会话标识；为空则新建会话")
    message: str = Field(min_length=1, description="顾客消息原文")


class ChatResponse(BaseModel):
    """非流式对话响应。"""

    session_id: str
    answer: str
    intent: str = ""
    tools: list[str] = Field(default_factory=list)
    audit: dict | None = None
    usage: dict = Field(default_factory=dict)
    cost: float = 0.0
    events: list[dict] = Field(default_factory=list)


class CartAddRequest(BaseModel):
    """加购请求。"""

    user_id: str = "demo_customer"
    name: str = Field(min_length=1, description="商品名称或片段")
    qty: int = Field(default=1, ge=1)


class KbDocumentRequest(BaseModel):
    """新增知识库文档。"""

    title: str = Field(min_length=1)
    content: str = Field(min_length=1)


class KbSearchRequest(BaseModel):
    """知识库检索请求。"""

    query: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=10)


class EvalRunRequest(BaseModel):
    """评估运行请求。"""

    scenario_id: str = Field(default="", description="场景编号；为空则跑全部自动化场景")
    user_id: str = "eval_customer"
