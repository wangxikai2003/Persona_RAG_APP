"""RAG 向量检索：`VectorStoreService.retrieve_chunks` 与 REST /api/knowledge/retrieve."""

import json
from unittest.mock import MagicMock
from uuid import uuid4

from fastapi.testclient import TestClient

from app.main import app
from app.models.maidx import ExtractedPageData
from app.services.vector_store_service import VectorStoreService

client = TestClient(app)


def test_retrieve_chunks_uses_chroma_when_memory_pages_empty(monkeypatch):
    """持久化 Chroma 有数据但进程内 extracted_pages 未恢复时，仍应能检索（避免 RAG 恒为空）。"""
    svc = VectorStoreService()
    svc.extracted_pages = []
    coll = MagicMock()
    coll.count.return_value = 1
    coll.query.return_value = {
        "ids": [["report.pdf:1:0"]],
        "documents": [["persistent chunk about management fees"]],
        "metadatas": [[{"source": "chroma"}]],
        "distances": [[0.2]],
    }
    svc._collection = coll
    monkeypatch.setattr(svc._embedding_service, "embed_texts", lambda texts: [[0.01] * 16])

    hits = svc.retrieve_chunks("management fees", top_k=5)
    assert len(hits) == 1
    assert hits[0]["method"] == "chroma"
    assert "management" in hits[0]["content"]
    coll.query.assert_called_once()


def test_retrieve_lexical_overlap_prefers_matching_tokens():
    svc = VectorStoreService()
    svc._collection = None
    svc.extracted_pages = [
        ExtractedPageData(
            source_file="notes.pdf",
            page_number=1,
            chunk_index=0,
            content="Discussed management fee rebates for Q4.",
            metadata={"demo": True},
            bbox=[0.0, 0.0, 1.0, 1.0],
        ),
        ExtractedPageData(
            source_file="other.pdf",
            page_number=1,
            chunk_index=0,
            content="Parking lot repairs budget sign-off.",  # 与 query 重合词少
            metadata={},
            bbox=[0.0, 0.0, 1.0, 1.0],
        ),
    ]
    hits = svc.retrieve_chunks("management fee Q4 rebates", top_k=2)
    assert len(hits) >= 1
    assert hits[0]["chunk_id"].startswith("notes.pdf")
    assert hits[0]["method"] == "lexical"


def test_knowledge_retrieve_post_empty_query_fails() -> None:
    resp = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-invalid",
            "action": "retrieve",
            "payload": {"query": "   ", "top_k": 5},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_knowledge_retrieve_invalid_action_fails() -> None:
    resp = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-action",
            "action": "wrong",
            "payload": {"query": "hello"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_knowledge_retrieve_defaults_top_k_when_omitted() -> None:
    resp = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-default-k",
            "action": "retrieve",
            "payload": {"query": "anything-nonempty"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["data"]["top_k"] == 8


def test_knowledge_retrieve_invalid_top_k_type_fails() -> None:
    resp = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-bad-k",
            "action": "retrieve",
            "payload": {"query": "test query", "top_k": "not-int"},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "top_k" in body["error"]["message"].lower()


def test_knowledge_retrieve_top_k_out_of_range_fails() -> None:
    resp = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-k-zero",
            "action": "retrieve",
            "payload": {"query": "test query", "top_k": 0},
        },
    )
    assert resp.status_code == 200
    assert resp.json()["ok"] is False

    resp2 = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-k-huge",
            "action": "retrieve",
            "payload": {"query": "test query", "top_k": 999},
        },
    )
    assert resp2.status_code == 200
    body = resp2.json()
    assert body["ok"] is False
    assert body["error"]["detail"]["max"] == 32


def test_knowledge_retrieve_returns_chunks_after_extract() -> None:
    token = uuid4().hex[:10]
    csv_body = f"Topic,AlphaCode,Batch\nRAG Lab,{token},B-22\n"
    schema_json = json.dumps(
        [
            {"name": "Topic", "type": "string", "required": True},
            {"name": "AlphaCode", "type": "string", "required": True},
            {"name": "Batch", "type": "string", "required": False},
        ]
    )
    ext = client.post(
        "/api/maidx/extract/upload",
        data={"request_id": "req-extract-prerag", "schema_json": schema_json},
        files={"file": (f"rag-{token}.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert ext.status_code == 200
    assert ext.json()["ok"] is True

    resp = client.post(
        "/api/knowledge/retrieve",
        json={
            "request_id": "req-rag-follow",
            "action": "retrieve",
            "payload": {"query": token, "top_k": 4},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["data"]["chunk_count"] >= 1
    assert isinstance(body["data"]["chunks"], list)
