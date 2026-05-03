"""maidx RAG 三主模式 × retrieval_focus 路由契约测试（含 SQL SELECT）。"""

from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

RAG_OK_CASES: tuple[tuple[dict, str, str], ...] = (
    ({"mode": "quick_query", "retrieval_focus": "hybrid"}, "quick_query", "hybrid"),
    ({"mode": "quick_query_sql"}, "quick_query", "structured"),
    ({"mode": "report_vector"}, "report", "document"),
    ({"mode": "precise"}, "precise_query", "hybrid"),
    (
        {"mode": "precise_query", "retrieval_focus": "structured"},
        "precise_query",
        "structured",
    ),
)


def test_maidx_rag_query_requires_mode(monkeypatch):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    resp = client.post(
        "/api/maidx/rag-query",
        json={
            "request_id": "r1",
            "action": "maidx_rag_query",
            "payload": {"database_id": "x", "mode": "bad", "query": "hello"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is False
    assert body.get("error", {}).get("code") == "VALIDATION_ERROR"


def test_maidx_rag_query_invalid_retrieval_focus(monkeypatch):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    resp = client.post(
        "/api/maidx/rag-query",
        json={
            "request_id": "r-bad-rf",
            "action": "maidx_rag_query",
            "payload": {
                "database_id": "x",
                "mode": "quick_query",
                "query": "hi",
                "retrieval_focus": "fancy",
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is False


def test_maidx_rag_query_db_not_found(monkeypatch):
    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    resp = client.post(
        "/api/maidx/rag-query",
        json={
            "request_id": "r2",
            "action": "maidx_rag_query",
            "payload": {"database_id": "nonexistent-db-id", "mode": "quick_query", "query": "hi"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is False
    assert body.get("error", {}).get("code") == "DB_NOT_FOUND"


@pytest.mark.parametrize("payload,p_mode,p_rf_api", RAG_OK_CASES)
def test_maidx_rag_query_success_mocked(payload, p_mode: str, p_rf_api: str, monkeypatch):
    import app.api.routes.maidx as maidx_mod

    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    monkeypatch.setattr(
        maidx_mod,
        "openai_compatible_chat_completion",
        lambda **kw: "mock",
    )

    mock_vs = MagicMock()
    mock_vs.retrieve_chunks.return_value = [
        {
            "chunk_id": "f.pdf:1:0",
            "content": "示例片段",
            "metadata": {"source_file": "f.pdf"},
            "relevance": 0.88,
        }
    ]
    app.state.runtime.vector_store = mock_vs

    resp = client.post(
        "/api/maidx/rag-query",
        json={
            "request_id": f"r-{p_mode}-{p_rf_api}",
            "action": "maidx_rag_query",
            "payload": {**payload, "query": "测试问题"},
        },
        headers={"X-DeepInfra-Api-Key": "test-key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is True
    data = body.get("data") or {}
    assert data.get("reply") == "mock"
    assert data.get("mode") == p_mode
    assert data.get("retrieval_focus") == p_rf_api


def test_maidx_rag_query_legacy_quick_alias_normalized_in_response(monkeypatch):
    import app.api.routes.maidx as maidx_mod

    monkeypatch.setenv("DEEPINFRA_API_KEY", "test-key")
    monkeypatch.setattr(
        maidx_mod,
        "openai_compatible_chat_completion",
        lambda **kw: "简短答案",
    )

    mock_vs = MagicMock()
    mock_vs.retrieve_chunks.return_value = [
        {
            "chunk_id": "f.pdf:1:0",
            "content": "示例片段",
            "metadata": {"source_file": "f.pdf"},
            "relevance": 0.88,
        }
    ]
    app.state.runtime.vector_store = mock_vs

    resp = client.post(
        "/api/maidx/rag-query",
        json={
            "request_id": "r-legacy-quick",
            "action": "maidx_rag_query",
            "payload": {"mode": "quick_query", "query": "测试问题"},
        },
        headers={"X-DeepInfra-Api-Key": "test-key"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is True
    data = body.get("data") or {}
    assert data.get("reply") == "简短答案"
    assert data.get("mode") == "quick_query"
    assert data.get("retrieval_focus") == "hybrid"
    assert isinstance(data.get("citations"), list)


def test_maidx_sql_select_rejects_non_select(monkeypatch):
    resp = client.post(
        "/api/maidx/sql-select",
        json={
            "request_id": "s1",
            "action": "maidx_sql_select",
            "payload": {"database_id": "any", "sql": "DELETE FROM t"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is False
    assert body.get("error", {}).get("code") == "VALIDATION_ERROR"


def test_maidx_rag_query_empty_catalog_skips_llm():
    """绑定库但尚无登记文档时直接提示，不调用向量包 / LLM（无需 API Key）。"""
    reg = app.state.runtime.db_registry
    db = reg.create_database(
        name="empty-catalog",
        description="",
        embedding_model="Qwen/Qwen3-Embedding-8B",
    )
    resp = client.post(
        "/api/maidx/rag-query",
        json={
            "request_id": "r-empty-cat",
            "action": "maidx_rag_query",
            "payload": {
                "database_id": db.database_id,
                "mode": "quick_query",
                "query": "hello",
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is True
    data = body.get("data") or {}
    assert "尚无登记文档" in (data.get("reply") or "")
    assert data.get("chunk_count") == 0
    assert data.get("mode") == "quick_query"
    assert data.get("retrieval_focus") == "hybrid"


def test_maidx_sql_select_unknown_db():
    resp = client.post(
        "/api/maidx/sql-select",
        json={
            "request_id": "s2",
            "action": "maidx_sql_select",
            "payload": {"database_id": "___missing___", "sql": "SELECT 1"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body.get("ok") is False
    assert body.get("error", {}).get("code") == "DB_NOT_FOUND"
