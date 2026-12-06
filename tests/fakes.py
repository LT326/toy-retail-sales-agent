"""测试替身：脚本化假模型。

为什么需要它：Agent 的行为约束（闸门、真实性校验、计价审计）都要在
不花钱、不依赖网络的前提下验证。假模型按顺序吐出预设回复，
其余环节（工具执行、闸门判定、审计）全部走真实代码。
"""

from langchain_core.messages import AIMessage, AIMessageChunk

USAGE = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}


def ai(content: str = "", tool_calls: list[dict] | None = None) -> AIMessage:
    """构造一条预设的 AI 回复。"""
    return AIMessage(content=content, tool_calls=tool_calls or [])


def call(name: str, args: dict | None = None, call_id: str = "call_1") -> dict:
    """构造一个 tool_call。"""
    return {
        "name": name,
        "args": args or {},
        "id": call_id,
        "type": "tool_call",
    }


class FakeLLM:
    """按顺序返回预设回复的假模型；支持 bind_tools / invoke / stream。"""

    def __init__(self, responses: list[AIMessage]):
        self.responses = list(responses)
        self.calls: list[list] = []
        self.bound_tools: list | None = None

    def bind_tools(self, tools, **kwargs):
        """记录绑定的工具并返回自身（假装是 Runnable）。"""
        self.bound_tools = tools
        return self

    def _next(self, messages):
        self.calls.append(messages)
        if not self.responses:
            raise AssertionError("FakeLLM 预设回复已用完")
        return self.responses.pop(0)

    def invoke(self, messages, **kwargs):
        """一次性返回。"""
        return self._next(messages)

    def stream(self, messages, **kwargs):
        """流式返回一个 chunk（内容与 tool_calls 都在里面）。"""
        message = self._next(messages)
        yield AIMessageChunk(
            content=message.content,
            tool_calls=message.tool_calls,
            usage_metadata=dict(USAGE),
        )


def factory_for(fake: FakeLLM):
    """把假模型包装成 build_llm 可用的工厂。"""

    def _factory(model=None, temperature=None, max_tokens=None):
        return fake

    return _factory
