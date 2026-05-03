"""POST /api/knowledge/similar：向量相似邻居 happy path。"""

from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app.main import app
from app.models.knowledge import KnowledgeNode

client = TestClient(app)


def test_knowledge_similar_nodes_happy_path(monkeypatch) -> None:
    runtime = app.state.runtime
    runtime.graph_snapshot.nodes = [
        KnowledgeNode(
            id="node-alpha",
            label="Quarterly Report",
            type="insight",
            summary="management fees discussion",
        )
    ]
    runtime.graph_snapshot.edges = []

    def fake_retrieve(_q: str, top_k: int = 8):
        return [
            {
                "chunk_id": "report.pdf:1:0",
                "content": "Fees and rebates for Q4 management.",
                "metadata": {"source_file": "report.pdf"},
                "distance": 0.12,
                "relevance": 0.88,
                "method": "chroma",
            }
        ]

    monkeypatch.setattr(runtime.vector_store, "retrieve_chunks", fake_retrieve)

    resp = client.post(
        "/api/knowledge/similar",
        json={
            "request_id": "req-sim-1",
            "action": "knowledge_similar_nodes",
            "payload": {"node_id": "node-alpha", "top_k": 5},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    data = body["data"]
    assert data["center_node_id"] == "node-alpha"
    assert len(data["neighbors"]) == 1
    n0 = data["neighbors"][0]
    assert n0["chunk_id"] == "report.pdf:1:0"
    assert n0["similarity"] == 0.88
    assert "label" in n0


def test_knowledge_similar_nodes_unknown_action_fails() -> None:
    resp = client.post(
        "/api/knowledge/similar",
        json={
            "request_id": "req-sim-bad",
            "action": "wrong",
            "payload": {"node_id": "x"},
        },
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is False


def test_knowledge_similar_nodes_missing_node_returns_not_found(monkeypatch) -> None:
    runtime = app.state.runtime
    runtime.graph_snapshot.nodes = []
    monkeypatch.setattr(
        runtime.vector_store,
        "retrieve_chunks",
        MagicMock(return_value=[]),
    )
    resp = client.post(
        "/api/knowledge/similar",
        json={
            "request_id": "req-sim-miss",
            "action": "knowledge_similar_nodes",
            "payload": {"node_id": "nope"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "NODE_NOT_FOUND"
