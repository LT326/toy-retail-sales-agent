"""接口测试：商品/购物车/订单/知识库/对话（TestClient + SQLite + 假模型）。"""

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver

from app.agent import runtime
from app.agent.graph import build_graph
from app.agent.llm import set_llm_factory
from app.main import app
from tests.fakes import FakeLLM, ai, call, factory_for


@pytest.fixture()
def client(session_factory):
    """TestClient：数据库已被 session_factory 指向 SQLite。"""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def chat_client(client):
    """带假模型与内存检查点的对话客户端。"""
    fake = FakeLLM([])
    set_llm_factory(factory_for(fake))
    runtime.set_graph(build_graph(checkpointer=MemorySaver()))
    yield client, fake
    set_llm_factory(None)
    runtime.set_graph(None)


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["database"] is True
    assert body["vector_store"] == "InMemoryVectorStore"


def test_products(client):
    resp = client.get("/api/products", params={"keyword": "恐龙"})
    assert resp.status_code == 200
    assert resp.json()["count"] == 1

    detail = client.get("/api/products/恐龙乐园")
    assert detail.status_code == 200
    assert detail.json()["price"] == 169.0

    missing = client.get("/api/products/查无此物")
    assert missing.status_code == 404


def test_cart_flow(client):
    resp = client.post(
        "/api/cart/items", json={"user_id": "u1", "name": "恐龙乐园", "qty": 2}
    )
    assert resp.status_code == 200
    assert resp.json()["cart"][0]["qty"] == 2

    over = client.post(
        "/api/cart/items", json={"user_id": "u1", "name": "恐龙乐园", "qty": 100}
    )
    assert over.status_code == 400

    listing = client.get("/api/cart", params={"user_id": "u1"})
    assert listing.json()["count"] == 1

    cleared = client.delete("/api/cart", params={"user_id": "u1"})
    assert cleared.json()["cleared"] == 2


def test_orders_and_cancel(client):
    client.post(
        "/api/cart/items", json={"user_id": "u1", "name": "抱抱熊毛绒公仔", "qty": 1}
    )
    # 走对话链路下单太重，这里直接用领域层建单，再测 REST 侧查询与取消
    from app.database import SessionLocal
    from app.domain import orders

    db = SessionLocal()
    try:
        order = orders.place_order(db, "u1", member=False, session_id="s1")
        db.commit()
    finally:
        db.close()

    listing = client.get("/api/orders", params={"user_id": "u1"})
    assert listing.json()["count"] == 1

    detail = client.get(f"/api/orders/{order['order_no']}")
    assert detail.json()["amounts"]["final_total"] == 89.0

    cancel = client.post(f"/api/orders/{order['order_no']}/cancel")
    assert cancel.json()["status"] == "已取消"

    again = client.post(f"/api/orders/{order['order_no']}/cancel")
    assert again.status_code == 400


def test_kb_endpoints(client):
    created = client.post(
        "/api/kb/documents",
        json={"title": "会员制度", "content": "# 会员制度\n\n## 会员权益\n\n全场 9 折。\n"},
    )
    assert created.status_code == 200
    assert created.json()["chunks"] >= 1

    docs = client.get("/api/kb/documents")
    assert docs.json()["count"] == 1

    doc_id = docs.json()["documents"][0]["id"]
    chunks = client.get(f"/api/kb/documents/{doc_id}/chunks")
    assert chunks.json()["count"] >= 1

    search = client.post("/api/kb/search", json={"query": "会员权益", "top_k": 2})
    assert search.json()["count"] >= 1


def test_eval_scenarios_listing(client):
    resp = client.get("/api/eval/scenarios")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 8
    assert {s["id"] for s in body["scenarios"]} >= {"T-01", "T-02", "T-03"}


def test_chat_endpoint(chat_client):
    client, fake = chat_client
    fake.responses.extend(
        [
            ai(tool_calls=[call("check_inventory", {"name": "恐龙乐园"}, "c1")]),
            ai("星橙积木·恐龙乐园目前有货，25 件。"),
        ]
    )
    resp = client.post(
        "/api/chat",
        json={"user_id": "u1", "session_id": "s1", "message": "恐龙乐园有货吗？"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["session_id"] == "s1"
    assert "25" in body["answer"]
    assert "check_inventory" in body["tools"]

    sessions = client.get("/api/sessions", params={"user_id": "u1"})
    assert sessions.json()["count"] == 1

    messages = client.get("/api/sessions/s1/messages")
    assert messages.json()["count"] == 2

    trace = client.get("/api/sessions/s1/trace")
    assert trace.json()["count"] >= 1


def test_chat_stream_endpoint(chat_client):
    client, fake = chat_client
    fake.responses.extend([ai("您好，我可以帮您挑玩具。")])
    with client.stream(
        "POST",
        "/api/chat/stream",
        json={"user_id": "u1", "session_id": "s2", "message": "你好"},
    ) as resp:
        assert resp.status_code == 200
        body = "".join(resp.iter_text())
    assert "data:" in body
    assert "[DONE]" in body
    assert "您好" in body
