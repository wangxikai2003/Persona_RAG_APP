import json

import pytest
from fastapi.testclient import TestClient
from pathlib import Path
from pydantic import ValidationError
from uuid import uuid4

from app.api.deps import get_extraction_service, get_runtime_state
from app.main import app
from app.models.maidx import ExtractedPageData
from app.services.db_registry_service import DatabaseRegistryService


client = TestClient(app)


def _seed_published_workspace_with_one_doc(prefix: str) -> tuple[str, str]:
    """创建库 → 上传一登记文档 → 「同步到知识网络」等价 REST，用于图谱非空快照测试。"""
    db_name = f"{prefix}-{uuid4().hex[:8]}"
    create_resp = client.post(
        "/api/db/create",
        json={
            "request_id": f"req-seed-{uuid4().hex[:8]}",
            "action": "db_create",
            "payload": {
                "name": db_name,
                "description": "pytest graph seed",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    ).json()
    assert create_resp["ok"] is True
    db_id = create_resp["data"]["database"]["database_id"]

    up = client.post(
        "/api/db/document/upload",
        data={"database_id": db_id},
        files={"file": (f"{prefix}.txt", b"fixture-body", "text/plain")},
    ).json()
    assert up["ok"] is True
    doc_id = up["data"]["document"]["document_id"]

    pub = client.post(
        "/api/knowledge/workspace/publish",
        json={
            "request_id": f"req-pub-{uuid4().hex[:8]}",
            "action": "knowledge_workspace_publish",
            "payload": {"database_id": db_id},
        },
    ).json()
    assert pub["ok"] is True
    return db_id, doc_id


def test_healthcheck() -> None:
    resp = client.get("/healthz")
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["data"]["status"] == "healthy"


def test_db_registry_persistence_survives_reinit(tmp_path: Path) -> None:
    storage_file = tmp_path / "databases.json"
    service = DatabaseRegistryService(storage_path=str(storage_file))
    created = service.create_database(
        name="persistent-db",
        description="persist me",
        embedding_model="Qwen/Qwen3-Embedding-8B",
    )
    assert created.database_id

    reloaded = DatabaseRegistryService(storage_path=str(storage_file))
    items = reloaded.list_databases()
    assert any(item.database_id == created.database_id for item in items)


def test_db_create_list_detail_upload_success_flow() -> None:
    db_name = f"demo-db-{uuid4().hex[:8]}"
    create_payload = {
        "request_id": "req-db-create-1",
        "action": "db_create",
        "payload": {
            "name": db_name,
            "description": "demo database",
            "embedding_model": "Qwen/Qwen3-Embedding-8B",
        },
    }
    create_resp = client.post("/api/db/create", json=create_payload)
    assert create_resp.status_code == 200
    create_json = create_resp.json()
    assert create_json["ok"] is True
    db_id = create_json["data"]["database"]["database_id"]

    list_resp = client.get("/api/db/list", params={"request_id": "req-db-list-1"})
    assert list_resp.status_code == 200
    list_json = list_resp.json()
    assert list_json["ok"] is True
    assert any(item["database_id"] == db_id for item in list_json["data"]["databases"])

    detail_resp = client.get(
        "/api/db/detail",
        params={"request_id": "req-db-detail-1", "database_id": db_id},
    )
    assert detail_resp.status_code == 200
    detail_json = detail_resp.json()
    assert detail_json["ok"] is True
    assert detail_json["data"]["database"]["name"] == db_name

    upload_payload = {
        "request_id": "req-db-upload-1",
        "action": "db_upload",
        "payload": {
            "database_id": db_id,
            "file_name": "factsheet.pdf",
        },
    }
    upload_resp = client.post("/api/db/upload", json=upload_payload)
    assert upload_resp.status_code == 200
    upload_json = upload_resp.json()
    assert upload_json["ok"] is True
    assert upload_json["data"]["database_id"] == db_id
    assert upload_json["data"]["status_flow"] == ["uploaded", "parsed", "indexed"]


def test_db_document_multipart_download_view_and_delete_file() -> None:
    db_name = f"blob-db-{uuid4().hex[:8]}"
    create_resp = client.post(
        "/api/db/create",
        json={
            "request_id": "req-bl-1",
            "action": "db_create",
            "payload": {
                "name": db_name,
                "description": "",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    )
    assert create_resp.status_code == 200
    db_id = create_resp.json()["data"]["database"]["database_id"]

    blob = b"hello-persist-test"
    up = client.post(
        "/api/db/document/upload",
        data={"database_id": db_id},
        files={"file": ("note.txt", blob, "text/plain")},
    )
    assert up.status_code == 200
    uj = up.json()
    assert uj["ok"] is True
    doc_id = uj["data"]["document"]["document_id"]
    assert uj["data"]["document"]["byte_size"] == len(blob)

    dl = client.get(
        "/api/db/document/file",
        params={"database_id": db_id, "document_id": doc_id},
    )
    assert dl.status_code == 200
    assert dl.content == blob

    inline = client.get(
        "/api/db/document/file",
        params={"database_id": db_id, "document_id": doc_id, "inline": "true"},
    )
    assert inline.status_code == 200
    assert "inline" in (inline.headers.get("content-disposition") or "").lower()

    rm = client.post(
        "/api/db/document/remove",
        json={
            "request_id": "req-bl-rm",
            "action": "db_document_remove",
            "payload": {"database_id": db_id, "document_id": doc_id},
        },
    )
    assert rm.status_code == 200
    miss = client.get(
        "/api/db/document/file",
        params={"database_id": db_id, "document_id": doc_id},
    )
    assert miss.status_code == 404


def test_db_update_rename_and_list_omits_documents() -> None:
    db_name = f"up-db-{uuid4().hex[:8]}"
    created = client.post(
        "/api/db/create",
        json={
            "request_id": "req-up-1",
            "action": "db_create",
            "payload": {
                "name": db_name,
                "description": "v1",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    ).json()
    assert created["ok"] is True
    db_id = created["data"]["database"]["database_id"]

    upload = client.post(
        "/api/db/upload",
        json={
            "request_id": "req-up-2",
            "action": "db_upload",
            "payload": {"database_id": db_id, "file_name": "sheet.xlsx"},
        },
    ).json()
    assert upload["ok"] is True

    lst = client.get("/api/db/list", params={"request_id": "req-up-3"}).json()
    row = next(x for x in lst["data"]["databases"] if x["database_id"] == db_id)
    assert row.get("documents") in (None, [])

    renamed = client.post(
        "/api/db/update",
        json={
            "request_id": "req-up-4",
            "action": "db_update",
            "payload": {"database_id": db_id, "name": f"{db_name}-2", "description": "v2"},
        },
    ).json()
    assert renamed["ok"] is True
    assert renamed["data"]["database"]["name"].endswith("-2")


def test_db_delete_removes_record() -> None:
    db_name = f"del-db-{uuid4().hex[:8]}"
    created = client.post(
        "/api/db/create",
        json={
            "request_id": "req-del-1",
            "action": "db_create",
            "payload": {
                "name": db_name,
                "description": "",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    ).json()
    assert created["ok"] is True
    db_id = created["data"]["database"]["database_id"]
    removed = client.post(
        "/api/db/delete",
        json={"request_id": "req-del-2", "action": "db_delete", "payload": {"database_id": db_id}},
    ).json()
    assert removed["ok"] is True
    detail = client.get(
        "/api/db/detail",
        params={"request_id": "req-del-3", "database_id": db_id},
    ).json()
    assert detail["ok"] is False


def test_db_remove_path_alias_matches_delete() -> None:
    db_name = f"del-rm-{uuid4().hex[:8]}"
    db_id = (
        client.post(
            "/api/db/create",
            json={
                "request_id": "req-rm-alias-1",
                "action": "db_create",
                "payload": {
                    "name": db_name,
                    "description": "",
                    "embedding_model": "Qwen/Qwen3-Embedding-8B",
                },
            },
        )
        .json()["data"]["database"]["database_id"]
    )
    removed = client.post(
        "/api/db/remove",
        json={"request_id": "req-rm-alias-2", "action": "db_delete", "payload": {"database_id": db_id}},
    ).json()
    assert removed["ok"] is True
    assert removed["data"]["database_id"] == db_id
    gone = client.get(
        "/api/db/detail",
        params={"request_id": "req-rm-alias-3", "database_id": db_id},
    ).json()
    assert gone["ok"] is False


def test_db_document_remove_updates_detail() -> None:
    db_name = f"doc-db-{uuid4().hex[:8]}"
    db_id = (
        client.post(
            "/api/db/create",
            json={
                "request_id": "req-rm-1",
                "action": "db_create",
                "payload": {
                    "name": db_name,
                    "description": "",
                    "embedding_model": "Qwen/Qwen3-Embedding-8B",
                },
            },
        )
        .json()["data"]["database"]["database_id"]
    )
    client.post(
        "/api/db/upload",
        json={
            "request_id": "req-rm-2",
            "action": "db_upload",
            "payload": {"database_id": db_id, "file_name": "a.pdf"},
        },
    )
    before = client.get(
        "/api/db/detail",
        params={"request_id": "req-rm-3", "database_id": db_id},
    ).json()
    assert before["ok"] is True
    assert len(before["data"]["database"]["documents"]) == 1
    fn = before["data"]["database"]["documents"][0]["file_name"]
    out = client.post(
        "/api/db/document/remove",
        json={
            "request_id": "req-rm-4",
            "action": "db_document_remove",
            "payload": {"database_id": db_id, "file_name": fn},
        },
    ).json()
    assert out["ok"] is True
    assert out["data"]["database_document_count"] == 0


def test_db_create_duplicate_name_returns_already_exists() -> None:
    db_name = f"dup-db-{uuid4().hex[:8]}"
    payload = {
        "request_id": "req-db-dup-1",
        "action": "db_create",
        "payload": {
            "name": db_name,
            "description": "db one",
            "embedding_model": "Qwen/Qwen3-Embedding-8B",
        },
    }
    assert client.post("/api/db/create", json=payload).json()["ok"] is True

    second_payload = {
        "request_id": "req-db-dup-2",
        "action": "db_create",
        "payload": {
            "name": db_name,
            "description": "db two",
            "embedding_model": "Qwen/Qwen3-Embedding-8B",
        },
    }
    duplicate_resp = client.post("/api/db/create", json=second_payload)
    duplicate_json = duplicate_resp.json()
    assert duplicate_resp.status_code == 200
    assert duplicate_json["ok"] is False
    assert duplicate_json["error"]["code"] == "DB_ALREADY_EXISTS"


def test_db_detail_not_found_returns_error() -> None:
    response = client.get(
        "/api/db/detail",
        params={"request_id": "req-db-not-found", "database_id": "db-does-not-exist"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["error"]["code"] == "DB_NOT_FOUND"


def test_db_upload_validation_error_when_file_missing() -> None:
    response = client.post(
        "/api/db/upload",
        json={
            "request_id": "req-db-upload-invalid",
            "action": "db_upload",
            "payload": {"database_id": "db-123"},
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is False
    assert payload["error"]["code"] == "VALIDATION_ERROR"


def test_settings_interfaces_endpoint() -> None:
    resp = client.get("/api/settings/interfaces", params={"request_id": "req-settings"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["request_id"] == "req-settings"
    assert data["data"]["provider"] == "DeepInfra"
    assert "embedding" in data["data"]["recommended"]
    assert "translation_and_assist" in data["data"]["recommended"]
    assert "docling" in data["data"]["recommended"]
    assert "sensevoice" in data["data"]["recommended"]
    assert "sensevoice_http_configured" in data["data"]
    assert "docling_http_configured" in data["data"]
    assert "local_whisper_configured" in data["data"]
    assert "local_faster_whisper" in data["data"]["recommended"]


def test_openapi_contract_endpoint() -> None:
    resp = client.get("/api/contracts/openapi", params={"request_id": "req-openapi"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["request_id"] == "req-openapi"
    assert "openapi" in data["data"]
    assert "manifest" in data["data"]
    assert data["data"]["manifest"]["contract_version"]
    assert data["data"]["manifest"]["openapi_sha256"]
    assert data["data"]["openapi"]["info"]["title"]


def test_openapi_export_endpoint(tmp_path: Path) -> None:
    output = tmp_path / "openapi.json"
    resp = client.post(
        "/api/contracts/openapi/export",
        params={"request_id": "req-openapi-export", "output_path": str(output)},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is True
    assert data["request_id"] == "req-openapi-export"
    assert data["data"]["path"] == str(output)
    assert "manifest_path" in data["data"]
    man_path = Path(data["data"]["manifest_path"])
    assert man_path.exists()
    assert data["data"]["sha256"] == data["data"]["manifest"]["openapi_sha256"]
    assert output.exists()
    assert output.read_text(encoding="utf-8").strip().startswith("{")


def test_maidx_extract_and_graph_snapshot() -> None:
    csv_body = "Management Fee,Fund Manager,Note\n12.50,Jane Advisor,Monthly report\n"
    schema_json = json.dumps(
        [
            {"name": "Management Fee", "type": "number", "required": False},
            {"name": "Fund Manager", "type": "string", "required": True},
        ]
    )
    extract_resp = client.post(
        "/api/maidx/extract/upload",
        data={"request_id": "req-maidx-1", "schema_json": schema_json},
        files={"file": ("demo_sheet.csv", csv_body.encode("utf-8"), "text/csv")},
    )
    assert extract_resp.status_code == 200
    extract_json = extract_resp.json()
    assert extract_json["ok"] is True
    assert "json" in extract_json["data"]
    pages = extract_json["data"]["extracted_pages"]
    assert pages and len(pages[0]["bbox"]) == 4
    assert extract_json["data"]["job_id"] == "req-maidx-1"
    assert extract_json["data"]["job_status"] == "succeeded"
    assert extract_json["data"]["job_status_url"] == "/api/maidx/jobs/req-maidx-1"
    assert "telemetry" in extract_json["data"]
    assert "docling" in extract_json["data"]["telemetry"]

    graph_resp = client.get("/api/knowledge/graph")
    assert graph_resp.status_code == 200
    graph_json = graph_resp.json()
    assert graph_json["ok"] is True
    # MAIDX「Run extract」仅写向量/库元数据，不再把逐行抽取结果自动灌入知识网络快照；发布工作区后由专门流程更新图谱。
    assert isinstance(graph_json["data"]["nodes"], list)


def test_maidx_extract_updates_target_database_stats() -> None:
    db_name = f"extract-db-{uuid4().hex[:8]}"
    create_payload = {
        "request_id": "req-db-create-extract",
        "action": "db_create",
        "payload": {
            "name": db_name,
            "description": "for extract binding",
            "embedding_model": "Qwen/Qwen3-Embedding-8B",
        },
    }
    create_resp = client.post("/api/db/create", json=create_payload)
    db_id = create_resp.json()["data"]["database"]["database_id"]

    extract_payload = {
        "request_id": "req-maidx-bind-db",
        "action": "extract",
        "payload": {
            "file_name": "db-bound.pdf",
            "database_id": db_id,
            "schema": [{"name": "Fund Manager", "type": "string", "required": True}],
        },
    }
    extract_resp = client.post("/api/maidx/extract", json=extract_payload)
    assert extract_resp.status_code == 200
    assert extract_resp.json()["ok"] is True

    detail_resp = client.get("/api/db/detail", params={"database_id": db_id})
    detail = detail_resp.json()
    assert detail["ok"] is True
    assert detail["data"]["database"]["document_count"] >= 1
    assert detail["data"]["database"]["updated_at"]


def test_maidx_extract_returns_db_not_found_for_unknown_target() -> None:
    payload = {
        "request_id": "req-maidx-missing-db",
        "action": "extract",
        "payload": {
            "file_name": "demo.pdf",
            "database_id": "db-missing-target",
            "schema": [{"name": "Management Fee", "type": "number", "required": False}],
        },
    }
    response = client.post("/api/maidx/extract", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert data["error"]["code"] == "DB_NOT_FOUND"


def test_maidx_extract_upload_updates_database_when_database_id_given() -> None:
    db_name = f"upload-db-{uuid4().hex[:8]}"
    create_resp = client.post(
        "/api/db/create",
        json={
            "request_id": "req-db-upload-extract",
            "action": "db_create",
            "payload": {
                "name": db_name,
                "description": "multipart extract binding",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    )
    db_id = create_resp.json()["data"]["database"]["database_id"]
    schema_json = json.dumps(
        [{"name": "Fund Manager", "type": "string", "required": True, "description": ""}]
    )

    multipart = client.post(
        "/api/maidx/extract/upload",
        data={
            "request_id": "req-maidx-multipart-db",
            "schema_json": schema_json,
            "database_id": db_id,
        },
        files={"file": ("upload-bound.pdf", b"%PDF-1.4\n", "application/pdf")},
    )
    assert multipart.status_code == 200
    assert multipart.json()["ok"] is True

    detail = client.get("/api/db/detail", params={"database_id": db_id}).json()
    assert detail["ok"] is True
    assert detail["data"]["database"]["document_count"] >= 1


def test_realtime_websocket() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-1",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 1200,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                },
            }
        )
        pre = ws.receive_json()
        assert pre["ok"] is True
        assert pre["data"]["event"] == "transcript.pending"
        assert pre["data"]["chunk_id"] == "chunk-1"
        data = ws.receive_json()
        assert data["ok"] is True
        assert data["data"]["event"] == "transcript.final"
        assert data["data"]["segment"]["session_id"] == "sess-1"
        assert "telemetry" in data["data"]
        assert "provider" in data["data"]["telemetry"]
        assert data["data"]["telemetry"]["audio_encoding"] == "webm_opus"


def test_realtime_websocket_rejects_unknown_audio_encoding() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-bad-encoding",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 10,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                    "audio_encoding": "pcm16",
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_realtime_websocket_accepts_chunks_with_non_monotonic_audio_offsets() -> None:
    """网络乱序时不应仅靠 offset 单调性拒收 chunk（implementation_plan Phase 1 稳定性）。"""
    chunk = {
        "session_id": "sess-order",
        "audio_base64": "ZmFrZQ==",
        "mime_type": "audio/webm;codecs=opus",
        "sample_rate": 16000,
        "channels": 1,
    }
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-ord-a",
                "action": "audio_chunk",
                "payload": {**chunk, "chunk_id": "chunk-later", "audio_offset_ms": 5000},
            }
        )
        first_pre = ws.receive_json()
        assert first_pre["ok"] is True
        assert first_pre["data"]["event"] == "transcript.pending"
        first = ws.receive_json()
        assert first["ok"] is True
        assert first["data"]["segment"]["session_id"] == "sess-order"
        ws.send_json(
            {
                "request_id": "req-rt-ord-b",
                "action": "audio_chunk",
                "payload": {**chunk, "chunk_id": "chunk-earlier", "audio_offset_ms": 800},
            }
        )
        second_pre = ws.receive_json()
        assert second_pre["ok"] is True
        assert second_pre["data"]["event"] == "transcript.pending"
        second = ws.receive_json()
        assert second["ok"] is True
        assert second["data"]["segment"]["session_id"] == "sess-order"
        assert second["data"]["telemetry"]["audio_encoding"] == "webm_opus"


def test_realtime_session_create_returns_complete_fields() -> None:
    payload = {
        "request_id": "req-session-1",
        "action": "session_create",
        "payload": {"meeting_id": "meeting-1", "sample_rate": 24000},
    }
    response = client.post("/api/realtime/session/create", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert data["data"]["session_id"] == "meeting-1"
    assert data["data"]["ws_url"] == "/ws/realtime/audio"
    assert data["data"]["rtc_config"]["codec"] == "opus_webm"
    assert data["data"]["rtc_config"]["sample_rate"] == 24000
    assert data["data"]["rtc_config"]["channels"] == 1
    assert data["data"]["rtc_config"]["mime_type"] == "audio/webm;codecs=opus"


def test_realtime_note_anchor_upsert_ack_shape_stable() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-anchor-1",
                "action": "note_anchor_upsert",
                "payload": {
                    "session_id": "sess-1",
                    "document_id": "doc-1",
                    "audio_offset_ms": 100,
                    "anchor_id": "a-1",
                    "note_text": "hello",
                    "source": "tiptap_on_update",
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is True
        assert data["data"]["event"] == "note.anchor.accepted"
        assert data["data"]["session_id"] == "sess-1"
        assert data["data"]["document_id"] == "doc-1"
        assert data["data"]["audio_offset_ms"] == 100
        assert data["data"]["anchor_id"] == "a-1"
        assert data["data"]["note_text"] == "hello"
        assert data["data"]["source"] == "tiptap_on_update"


def test_realtime_note_anchor_rejects_oversized_note_text() -> None:
    """`EditorAnchorUpdate.note_text` 上限与模型一致；超长必须由 WS 返回 VALIDATION_ERROR（Phase 1）。"""
    oversized = "N" * 200_001
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-anchor-text-too-long",
                "action": "note_anchor_upsert",
                "payload": {
                    "session_id": "sess-1",
                    "document_id": "doc-1",
                    "audio_offset_ms": 0,
                    "anchor_id": "a-big",
                    "note_text": oversized,
                    "source": "manual",
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert data["request_id"] == "req-anchor-text-too-long"
        detail = data["error"].get("detail") or {}
        assert "errors" in detail


def test_realtime_note_anchor_accepts_note_text_at_model_max_length() -> None:
    body = "M" * 200_000
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-anchor-text-max",
                "action": "note_anchor_upsert",
                "payload": {
                    "session_id": "sess-1",
                    "document_id": "doc-1",
                    "audio_offset_ms": 50,
                    "anchor_id": "a-max-body",
                    "note_text": body,
                    "source": "manual",
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is True
        assert data["request_id"] == "req-anchor-text-max"
        assert data["data"]["event"] == "note.anchor.accepted"
        assert len(data["data"]["note_text"]) == 200_000


def test_realtime_note_anchor_rejects_anchor_id_above_max_length() -> None:
    long_id = "x" * 321
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-anchor-id-too-long",
                "action": "note_anchor_upsert",
                "payload": {
                    "session_id": "sess-1",
                    "document_id": "doc-1",
                    "audio_offset_ms": 10,
                    "anchor_id": long_id,
                    "note_text": "short",
                    "source": "tiptap_on_update",
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert data["request_id"] == "req-anchor-id-too-long"


def test_realtime_websocket_unsupported_action_returns_error_code() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-unsupported",
                "action": "not_supported",
                "payload": {},
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "UNSUPPORTED_ACTION"
        assert data["request_id"] == "req-rt-unsupported"
        assert isinstance(data["timestamp"], str)
        assert data["data"] == {}


def test_realtime_websocket_bad_envelope_for_non_object() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(["not", "an", "object"])
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "BAD_ENVELOPE"
        assert data["request_id"] == "unknown"
        assert isinstance(data["timestamp"], str)
        assert data["data"] == {}


def test_realtime_websocket_payload_validation_error() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-invalid-payload",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    # chunk_id intentionally missing
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 10,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert data["request_id"] == "req-rt-invalid-payload"


def test_realtime_websocket_rejects_empty_audio_base64() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-empty-audio",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "",
                    "audio_offset_ms": 10,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert data["request_id"] == "req-rt-empty-audio"


def test_realtime_websocket_rejects_audio_base64_over_limit() -> None:
    oversized = "A" * 2_000_001
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-big-audio",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-big",
                    "audio_base64": oversized,
                    "audio_offset_ms": 10,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_realtime_audio_chunk_rejects_offset_above_model_cap() -> None:
    """`AudioChunkPayload.audio_offset_ms` 上界与 models 一致（24h 毫秒）。"""
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-off-cap",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 86_400_000 + 1,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"
        assert data["request_id"] == "req-rt-off-cap"


def test_realtime_audio_chunk_rejects_zero_sample_rate() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-sr-zero",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 0,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 0,
                    "channels": 1,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_realtime_audio_chunk_rejects_channels_above_model_cap() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-ch-many",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 0,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 33,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_realtime_audio_chunk_rejects_language_hint_too_long() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-lang-hint",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "sess-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "ZmFrZQ==",
                    "audio_offset_ms": 0,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                    "language_hint": "x" * 33,
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_realtime_note_anchor_rejects_audio_offset_above_day_cap() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-anchor-off-cap",
                "action": "note_anchor_upsert",
                "payload": {
                    "session_id": "sess-1",
                    "document_id": "doc-1",
                    "audio_offset_ms": 86_400_000 + 1,
                    "anchor_id": "a-1",
                    "note_text": "x",
                    "source": "manual",
                },
            }
        )
        data = ws.receive_json()
        assert data["ok"] is False
        assert data["error"]["code"] == "VALIDATION_ERROR"


def test_realtime_websocket_ping_pong() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-rt-ping",
                "action": "ping",
                "payload": {},
            }
        )
        data = ws.receive_json()
        assert data["ok"] is True
        assert data["request_id"] == "req-rt-ping"
        assert data["data"]["event"] == "pong"


def test_maidx_extract_empty_schema_returns_validation_error() -> None:
    payload = {
        "request_id": "req-maidx-empty-schema",
        "action": "extract",
        "payload": {
            "file_name": "demo.pdf",
            "schema": [],
        },
    }
    response = client.post("/api/maidx/extract", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert data["error"]["code"] == "VALIDATION_ERROR"
    assert data["request_id"] == "req-maidx-empty-schema"


def test_maidx_extract_internal_failure_returns_extract_failed() -> None:
    class FailingExtractionService:
        def extract(self, payload):  # noqa: ANN001
            raise RuntimeError("boom")

    app.dependency_overrides[get_extraction_service] = lambda: FailingExtractionService()
    try:
        payload = {
            "request_id": "req-maidx-fail",
            "action": "extract",
            "payload": {
                "file_name": "demo.pdf",
                "schema": [{"name": "FieldA", "type": "string", "required": True}],
            },
        }
        response = client.post("/api/maidx/extract", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is False
        assert data["error"]["code"] == "EXTRACT_FAILED"
        assert data["request_id"] == "req-maidx-fail"
    finally:
        app.dependency_overrides.pop(get_extraction_service, None)


def test_knowledge_graph_internal_failure_returns_snapshot_failed() -> None:
    class BrokenSnapshot:
        def model_dump(self, by_alias: bool = True):  # noqa: FBT001, ARG002
            raise RuntimeError("snapshot broken")

    class FakeRuntime:
        graph_snapshot = BrokenSnapshot()

    app.dependency_overrides[get_runtime_state] = lambda: FakeRuntime()
    try:
        response = client.get("/api/knowledge/graph", params={"request_id": "req-graph-fail"})
        assert response.status_code == 200
        data = response.json()
        assert data["ok"] is False
        assert data["error"]["code"] == "SNAPSHOT_FAILED"
        assert data["request_id"] == "req-graph-fail"
    finally:
        app.dependency_overrides.pop(get_runtime_state, None)


def test_knowledge_websocket_initial_snapshot_shape_stable() -> None:
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        data = ws.receive_json()
        assert data["ok"] is True
        assert isinstance(data["request_id"], str)
        assert isinstance(data["timestamp"], str)
        assert data["error"] is None
        assert data["data"]["event"] == "snapshot_replace"
        assert data["data"]["source"] == "ExtractedPageData"
        assert "graph_version" in data["data"]
        assert "nodes" in data["data"]
        assert "edges" in data["data"]


def test_knowledge_graph_snapshot_contract_matches_ws_snapshot_shape() -> None:
    rest_response = client.get("/api/knowledge/graph", params={"request_id": "req-graph-shape"})
    assert rest_response.status_code == 200
    rest_data = rest_response.json()
    assert rest_data["ok"] is True
    assert rest_data["data"]["event"] == "snapshot_replace"
    assert rest_data["data"]["source"] == "ExtractedPageData"
    assert "graph_version" in rest_data["data"]
    assert "nodes" in rest_data["data"]
    assert "edges" in rest_data["data"]

    with client.websocket_connect("/ws/knowledge/updates") as ws:
        ws_data = ws.receive_json()
        assert ws_data["ok"] is True
        assert set(rest_data["data"].keys()) == set(ws_data["data"].keys())
        assert (
            rest_data["data"] == ws_data["data"]
        ), "REST 与 WS 握手首包 `data` 必须逐字段一致（PM P0 Knowledge 快照）"


def test_maidx_extract_does_not_broadcast_knowledge_increment() -> None:
    """MAIDX 抽取只写本地向量/登记；不得再向 Knowledge WS 推 node_upsert 或改写 REST 图谱版本。"""
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        ws.receive_json()
        g0 = client.get("/api/knowledge/graph", params={"request_id": "req-maidx-graph-0"}).json()
        assert g0["ok"] is True
        v0 = g0["data"]["graph_version"]

        payload = {
            "request_id": "req-maidx-no-kn-inc",
            "action": "extract",
            "payload": {
                "file_name": "increment-demo.pdf",
                "schema": [
                    {"name": "Management Fee", "type": "number", "required": False},
                ],
            },
        }
        extract_response = client.post("/api/maidx/extract", json=payload)
        assert extract_response.status_code == 200
        assert extract_response.json()["ok"] is True

        g1 = client.get("/api/knowledge/graph", params={"request_id": "req-maidx-graph-1"}).json()
        assert g1["ok"] is True
        assert g1["data"]["graph_version"] == v0


def test_knowledge_websocket_snapshot_fanout_dual_subscribers_on_workspace_publish() -> None:
    """双开 Knowledge WS 时，工作区发布应对两路下发同一 snapshot_replace 契约（Gate-3）。"""
    db_id, _doc_id = _seed_published_workspace_with_one_doc("dualfan")
    req_pub = "req-k-ws-dual-fan-publish"
    pub = client.post(
        "/api/knowledge/workspace/publish",
        json={
            "request_id": req_pub,
            "action": "knowledge_workspace_publish",
            "payload": {"database_id": db_id},
        },
    ).json()
    assert pub["ok"] is True

    with client.websocket_connect("/ws/knowledge/updates") as ws_a:
        with client.websocket_connect("/ws/knowledge/updates") as ws_b:
            snap_a = ws_a.receive_json()
            snap_b = ws_b.receive_json()
            assert snap_a["ok"] is True and snap_b["ok"] is True

            req_pub = "req-k-ws-dual-fan-2"
            client.post(
                "/api/knowledge/workspace/publish",
                json={
                    "request_id": req_pub,
                    "action": "knowledge_workspace_publish",
                    "payload": {"database_id": db_id},
                },
            )

            msg_a = ws_a.receive_json()
            msg_b = ws_b.receive_json()
            assert msg_a["ok"] is True and msg_b["ok"] is True
            assert msg_a["request_id"] == msg_b["request_id"] == req_pub
            assert msg_a["data"] == msg_b["data"]
            assert msg_a["data"]["event"] == "snapshot_replace"
            assert msg_a["data"]["source"] == "ExtractedPageData"


def test_knowledge_workspace_publish_creates_parent_and_docs() -> None:
    db_name = f"ws-kg-{uuid4().hex[:8]}"
    create_resp = client.post(
        "/api/db/create",
        json={
            "request_id": "req-ws-kg-create",
            "action": "db_create",
            "payload": {
                "name": db_name,
                "description": "workspace publish test",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    )
    assert create_resp.status_code == 200
    create_json = create_resp.json()
    assert create_json["ok"] is True
    db_id = create_json["data"]["database"]["database_id"]

    up = client.post(
        "/api/db/document/upload",
        data={"database_id": db_id},
        files={"file": ("ws_note.txt", b"workspace-doc-body", "text/plain")},
    )
    assert up.status_code == 200
    up_json = up.json()
    assert up_json["ok"] is True
    doc_id = up_json["data"]["document"]["document_id"]

    pub = client.post(
        "/api/knowledge/workspace/publish",
        json={
            "request_id": "req-ws-kg-pub",
            "action": "knowledge_workspace_publish",
            "payload": {"database_id": db_id},
        },
    )
    assert pub.status_code == 200
    pub_json = pub.json()
    assert pub_json["ok"] is True
    data = pub_json["data"]
    nodes = data["nodes"]
    edges = data["edges"]
    parent_id = f"db-workspace-{db_id}"
    db_parents = [n for n in nodes if n.get("type") == "database" and n.get("id") == parent_id]
    assert len(db_parents) == 1
    child_id = f"{parent_id}-doc-{doc_id}"
    doc_children = [n for n in nodes if n.get("type") == "document" and n.get("id") == child_id]
    assert len(doc_children) == 1
    contains = [
        e
        for e in edges
        if e.get("relation") == "contains"
        and e.get("source") == parent_id
        and e.get("target") == child_id
    ]
    assert len(contains) == 1


def test_knowledge_delete_node_removes_snapshot_and_broadcasts_snapshot_replace() -> None:
    db_id, doc_id = _seed_published_workspace_with_one_doc("del-node")
    g_before = client.get("/api/knowledge/graph", params={"request_id": "req-k-graph-before-del"}).json()
    assert g_before["ok"] is True
    parent_id = f"db-workspace-{db_id}"
    node_id = f"{parent_id}-doc-{doc_id}"
    assert node_id in {n["id"] for n in g_before["data"]["nodes"]}, "fixture should publish workspace doc nodes"
    v_before = g_before["data"]["graph_version"]

    with client.websocket_connect("/ws/knowledge/updates") as ws:
        _snapshot = ws.receive_json()
        del_resp = client.post(
            "/api/knowledge/node/delete",
            json={
                "request_id": "req-k-delete-node",
                "action": "knowledge_delete_node",
                "payload": {"node_id": node_id},
            },
        ).json()
        assert del_resp["ok"] is True
        assert node_id not in {n["id"] for n in del_resp["data"]["nodes"]}
        assert del_resp["data"]["graph_version"] >= v_before
        ws_msg = ws.receive_json()
        assert ws_msg["ok"] is True
        assert ws_msg["data"]["event"] == "snapshot_replace"
        assert ws_msg["data"]["source"] == "ExtractedPageData"
        assert node_id not in {n["id"] for n in ws_msg["data"]["nodes"]}

    miss = client.post(
        "/api/knowledge/node/delete",
        json={
            "request_id": "req-k-delete-missing",
            "action": "knowledge_delete_node",
            "payload": {"node_id": "no-such-node-xyz"},
        },
    ).json()
    assert miss["ok"] is False
    assert miss["error"]["code"] == "NODE_NOT_FOUND"


def test_knowledge_graph_version_stable_across_extracts_without_publish() -> None:
    """MAIDX 抽取不更新图谱；多次 extract 不应抬升 REST graph_version。"""
    g0 = client.get("/api/knowledge/graph", params={"request_id": "req-gv-rest-0"}).json()
    assert g0["ok"] is True
    v0 = g0["data"]["graph_version"]

    r1 = client.post(
        "/api/maidx/extract",
        json={
            "request_id": "req-gv-extract-1",
            "action": "extract",
            "payload": {
                "file_name": "mono-a.pdf",
                "schema": [{"name": "X", "type": "string", "required": True}],
            },
        },
    )
    assert r1.status_code == 200
    assert r1.json()["ok"] is True
    g1 = client.get("/api/knowledge/graph", params={"request_id": "req-gv-rest-1"}).json()
    assert g1["ok"] is True
    assert g1["data"]["graph_version"] == v0

    r2 = client.post(
        "/api/maidx/extract",
        json={
            "request_id": "req-gv-extract-2",
            "action": "extract",
            "payload": {
                "file_name": "mono-b.pdf",
                "schema": [{"name": "Y", "type": "string", "required": True}],
            },
        },
    )
    assert r2.status_code == 200
    assert r2.json()["ok"] is True
    g2 = client.get("/api/knowledge/graph", params={"request_id": "req-gv-rest-2"}).json()
    assert g2["ok"] is True
    assert g2["data"]["graph_version"] == v0


def test_knowledge_websocket_snapshot_versions_strictly_increase_on_republish() -> None:
    """连续「工作区发布」经由 WS 下发 snapshot_replace，`graph_version` 严格递增。"""
    db_id, _doc = _seed_published_workspace_with_one_doc("ws-pub-seq")
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        snap = ws.receive_json()
        assert snap["ok"] is True
        v_snap = snap["data"]["graph_version"]

        rid1 = "req-ws-pub-1"
        client.post(
            "/api/knowledge/workspace/publish",
            json={
                "request_id": rid1,
                "action": "knowledge_workspace_publish",
                "payload": {"database_id": db_id},
            },
        )
        msg1 = ws.receive_json()
        assert msg1["ok"] is True
        assert msg1["request_id"] == rid1
        assert msg1["data"]["event"] == "snapshot_replace"
        v1 = msg1["data"]["graph_version"]
        assert v1 > v_snap

        rid2 = "req-ws-pub-2"
        client.post(
            "/api/knowledge/workspace/publish",
            json={
                "request_id": rid2,
                "action": "knowledge_workspace_publish",
                "payload": {"database_id": db_id},
            },
        )
        msg2 = ws.receive_json()
        assert msg2["ok"] is True
        assert msg2["request_id"] == rid2
        assert msg2["data"]["event"] == "snapshot_replace"
        assert msg2["data"]["graph_version"] > v1


def test_knowledge_websocket_ping_pong() -> None:
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        _ = ws.receive_json()
        ws.send_text("ping")
        pong = ws.receive_json()
        assert pong["ok"] is True
        assert pong["data"]["event"] == "pong"
        assert pong["data"]["source"] == "knowledge_ws"


def test_knowledge_ws_snapshot_request_matches_rest_and_preserves_request_id() -> None:
    """Gate-3 / PM：重连后可用 RORO 帧显式拉回与 GET /api/knowledge/graph 同构的 snapshot。"""
    _seed_published_workspace_with_one_doc("ws-resync")
    rest = client.get("/api/knowledge/graph", params={"request_id": "req-rest-parity-for-ws"}).json()
    assert rest["ok"] is True
    expected_snapshot = rest["data"]

    with client.websocket_connect("/ws/knowledge/updates") as ws:
        first = ws.receive_json()
        assert first["ok"] is True
        assert first["data"] == expected_snapshot

        ws.send_json(
            {"request_id": "client-resync-1", "action": "snapshot_request", "payload": {}},
        )
        echoed = ws.receive_json()
        assert echoed["ok"] is True
        assert echoed["request_id"] == "client-resync-1"
        assert echoed["data"] == expected_snapshot

        ws.send_json({"request_id": "client-resync-2", "action": "graph_resync", "payload": {}})
        aliased = ws.receive_json()
        assert aliased["ok"] is True
        assert aliased["request_id"] == "client-resync-2"
        assert aliased["data"] == expected_snapshot


def test_knowledge_ws_unknown_action_returns_validation_error() -> None:
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        ws.receive_json()
        ws.send_json({"request_id": "req-unknown-ws-act", "action": "frobnicate", "payload": {}})
        err = ws.receive_json()
        assert err["ok"] is False
        assert err["error"]["code"] == "VALIDATION_ERROR"
        assert "snapshot_request" in str(err["error"]["detail"]).lower()


def test_knowledge_ws_non_json_object_plain_text_returns_bad_envelope() -> None:
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        ws.receive_json()
        ws.send_text("not-json-at-all")
        err = ws.receive_json()
        assert err["ok"] is False
        assert err["error"]["code"] == "BAD_ENVELOPE"


def test_knowledge_ws_malformed_roro_envelope_returns_bad_envelope() -> None:
    with client.websocket_connect("/ws/knowledge/updates") as ws:
        ws.receive_json()
        ws.send_json({"request_id": "broken", "payload": {}})
        err = ws.receive_json()
        assert err["ok"] is False
        assert err["error"]["code"] == "BAD_ENVELOPE"
        assert "errors" in (err["error"].get("detail") or {})


def test_maidx_extract_upload_endpoint() -> None:
    schema_json = '[{"name":"Management Fee","type":"number","required":false}]'
    response = client.post(
        "/api/maidx/extract/upload",
        data={
            "request_id": "req-upload-1",
            "schema_json": schema_json,
        },
        files={"file": ("demo.pdf", b"%PDF-fake", "application/pdf")},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["request_id"] == "req-upload-1"
    assert "json" in payload["data"]
    assert payload["data"]["job_id"] == "req-upload-1"
    assert payload["data"]["job_status"] == "succeeded"


def test_maidx_extract_upload_invalid_schema_json_returns_validation_error() -> None:
    resp = client.post(
        "/api/maidx/extract/upload",
        data={"request_id": "req-upload-bad-json", "schema_json": "not-valid-json{{{["},
        files={"file": ("demo.pdf", b"x", "application/pdf")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "detail" in body["error"]
    assert "reason" in body["error"]["detail"]


def test_maidx_extract_upload_empty_schema_returns_validation_error() -> None:
    resp = client.post(
        "/api/maidx/extract/upload",
        data={"request_id": "req-upload-empty-schema", "schema_json": "[]"},
        files={"file": ("demo.pdf", b"x", "application/pdf")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "schema" in body["error"]["message"].lower()


def test_maidx_extract_upload_invalid_schema_field_type_returns_validation_error() -> None:
    schema_json = json.dumps([{"name": "Bad", "type": "integer"}])
    resp = client.post(
        "/api/maidx/extract/upload",
        data={"request_id": "req-upload-bad-field-type", "schema_json": schema_json},
        files={"file": ("demo.pdf", b"x", "application/pdf")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "detail" in body["error"]


def test_maidx_extract_upload_unknown_database_returns_db_not_found() -> None:
    schema_json = json.dumps([{"name": "Fund Manager", "type": "string", "required": True}])
    resp = client.post(
        "/api/maidx/extract/upload",
        data={
            "request_id": "req-upload-unknown-db",
            "schema_json": schema_json,
            "database_id": "db-does-not-exist-upload",
        },
        files={"file": ("demo.pdf", b"%PDF-fake-page", "application/pdf")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "DB_NOT_FOUND"


def test_maidx_job_status_created_after_extract() -> None:
    payload = {
        "request_id": "req-job-1",
        "action": "extract",
        "payload": {
            "file_name": "job-demo.pdf",
            "schema": [
                {"name": "Fund Manager", "type": "string", "required": True},
            ],
        },
    }
    response = client.post("/api/maidx/extract", json=payload)
    assert response.status_code == 200
    assert response.json()["ok"] is True

    status_resp = client.get("/api/maidx/jobs/req-job-1", params={"request_id": "req-status-1"})
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["ok"] is True
    assert status_data["data"]["job"]["job_id"] == "req-job-1"
    assert status_data["data"]["job"]["status"] == "succeeded"
    assert "telemetry" in status_data["data"]["job"]


def test_maidx_job_list_endpoint() -> None:
    response = client.get("/api/maidx/jobs", params={"request_id": "req-jobs-list"})
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is True
    assert isinstance(data["data"]["jobs"], list)


def test_maidx_job_list_and_detail_respect_database_scope() -> None:
    """GET /api/maidx/jobs?database_id= 仅返回该库任务；详情带 database_id 时不泄漏其它库。"""
    create_resp = client.post(
        "/api/db/create",
        json={
            "request_id": f"req-scoped-db-{uuid4().hex[:6]}",
            "action": "db_create",
            "payload": {
                "name": f"scope-a-{uuid4().hex[:6]}",
                "description": "",
                "embedding_model": "Qwen/Qwen3-Embedding-8B",
            },
        },
    )
    assert create_resp.status_code == 200
    db_a = create_resp.json()["data"]["database"]["database_id"]

    job_scoped = f"req-extract-scoped-{uuid4().hex[:8]}"
    extract_scoped = client.post(
        "/api/maidx/extract",
        json={
            "request_id": job_scoped,
            "action": "extract",
            "payload": {
                "file_name": "scoped.pdf",
                "database_id": db_a,
                "schema": [{"name": "Fund Manager", "type": "string", "required": True}],
            },
        },
    )
    assert extract_scoped.status_code == 200
    assert extract_scoped.json()["ok"] is True

    job_legacy = f"req-extract-legacy-{uuid4().hex[:8]}"
    extract_legacy = client.post(
        "/api/maidx/extract",
        json={
            "request_id": job_legacy,
            "action": "extract",
            "payload": {
                "file_name": "legacy.pdf",
                "schema": [{"name": "Fund Manager", "type": "string", "required": True}],
            },
        },
    )
    assert extract_legacy.status_code == 200
    assert extract_legacy.json()["ok"] is True

    scoped_list = client.get(
        "/api/maidx/jobs",
        params={"request_id": "req-list-scoped", "database_id": db_a},
    )
    assert scoped_list.status_code == 200
    scoped_jobs = scoped_list.json()["data"]["jobs"]
    ids_scoped = {j["job_id"] for j in scoped_jobs}
    assert job_scoped in ids_scoped
    assert job_legacy not in ids_scoped

    wrong_detail = client.get(
        f"/api/maidx/jobs/{job_scoped}",
        params={"request_id": "req-detail-wrong", "database_id": "db-other"},
    )
    assert wrong_detail.status_code == 200
    assert wrong_detail.json()["ok"] is False

    ok_detail = client.get(
        f"/api/maidx/jobs/{job_scoped}",
        params={"request_id": "req-detail-ok", "database_id": db_a},
    )
    assert ok_detail.status_code == 200
    assert ok_detail.json()["ok"] is True
    assert ok_detail.json()["data"]["job"]["database_id"] == db_a


def test_maidx_job_not_found() -> None:
    response = client.get("/api/maidx/jobs/not-exist", params={"request_id": "req-job-missing"})
    assert response.status_code == 200
    data = response.json()
    assert data["ok"] is False
    assert data["error"]["code"] == "JOB_NOT_FOUND"


def test_assist_chat_returns_reply_with_mock_llm(monkeypatch) -> None:
    import app.api.routes.assist as assist_route

    def fake_completion(**kwargs):  # noqa: ARG001
        return "synthetic zh reply"

    monkeypatch.setattr(assist_route, "openai_compatible_chat_completion", fake_completion)
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-mock",
            "action": "assist_chat",
            "payload": {
                "messages": [{"role": "user", "content": "Briefly introduce yourself."}],
            },
        },
        headers={"X-DeepInfra-Api-Key": "test-api-key-token"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["ok"] is True
    assert payload["data"]["reply"] == "synthetic zh reply"


def test_assist_chat_requires_api_key(monkeypatch) -> None:
    from app.core.settings import settings

    monkeypatch.setattr(settings, "deepinfra_api_key", "")
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-auth",
            "action": "assist_chat",
            "payload": {
                "messages": [{"role": "user", "content": "Hi"}],
            },
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ok"] is False
    assert data["error"]["code"] == "LLM_AUTH_MISSING"


def test_assist_chat_wrong_action_returns_validation_error() -> None:
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-wrong-act",
            "action": "not_assist_chat",
            "payload": {"messages": [{"role": "user", "content": "Hi"}]},
        },
        headers={"X-DeepInfra-Api-Key": "k"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["detail"]["expected_action"] == "assist_chat"


def test_assist_chat_empty_messages_returns_validation_error() -> None:
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-empty",
            "action": "assist_chat",
            "payload": {"messages": []},
        },
        headers={"X-DeepInfra-Api-Key": "k"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "non-empty array" in body["error"]["message"].lower()


def test_assist_chat_invalid_role_returns_validation_error_with_index() -> None:
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-bad-role",
            "action": "assist_chat",
            "payload": {"messages": [{"role": "tool", "content": "x"}]},
        },
        headers={"X-DeepInfra-Api-Key": "k"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["detail"]["index"] == 0


def test_assist_chat_message_item_not_object_returns_validation_error() -> None:
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-msg-scalar",
            "action": "assist_chat",
            "payload": {"messages": ["not-a-dict"]},
        },
        headers={"X-DeepInfra-Api-Key": "k"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["detail"]["index"] == 0


def test_assist_chat_blank_content_returns_validation_error() -> None:
    resp = client.post(
        "/api/assist/chat",
        json={
            "request_id": "req-assist-blank-content",
            "action": "assist_chat",
            "payload": {"messages": [{"role": "user", "content": "   "}]},
        },
        headers={"X-DeepInfra-Api-Key": "k"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"


def test_maidx_extract_invalid_schema_field_type_returns_validation_error() -> None:
    resp = client.post(
        "/api/maidx/extract",
        json={
            "request_id": "req-extract-bad-schema-type",
            "action": "extract",
            "payload": {
                "file_name": "dummy.pdf",
                "schema": [{"name": "N", "type": "integer"}],
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "errors" in body["error"]["detail"]


def test_maidx_extract_rejects_case_insensitive_duplicate_schema_names() -> None:
    resp = client.post(
        "/api/maidx/extract",
        json={
            "request_id": "req-extract-dup-schema",
            "action": "extract",
            "payload": {
                "file_name": "dup-col.pdf",
                "schema": [
                    {"name": "Management Fee", "type": "string", "required": True},
                    {"name": " management fee ", "type": "number", "required": False},
                ],
            },
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert "errors" in body["error"]["detail"]
    err_blob = str(body["error"]["detail"]["errors"]).lower()
    assert "duplicate" in err_blob or "schema_field_names" in err_blob


def test_realtime_session_create_records_optional_llm_header_prefs() -> None:
    sid = f"meet-pref-{uuid4().hex[:6]}"
    client.post(
        "/api/realtime/session/create",
        json={
            "request_id": "req-realtime-pre",
            "action": "whatever",
            "payload": {"meeting_id": sid, "sample_rate": 44100},
        },
        headers={
            "X-DeepInfra-Api-Key": "sess-key-val",
            "X-Llm-Base-Url": "https://api.example/v1/chat",
            "X-Llm-Model": "demo-model",
        },
    )
    runtime = client.app.state.runtime
    try:
        assert runtime.realtime_ai_prefs[sid]["api_key"] == "sess-key-val"
        assert runtime.realtime_ai_prefs[sid]["chat_url"] == "https://api.example/v1/chat"
        assert runtime.realtime_ai_prefs[sid]["chat_model"] == "demo-model"
    finally:
        runtime.realtime_ai_prefs.pop(sid, None)


def test_extracted_page_data_bbox_must_be_four_floats() -> None:
    ExtractedPageData(
        source_file="x.pdf",
        page_number=1,
        chunk_index=0,
        content="ok",
        bbox=[0.0, 0.1, 0.9, 1.0],
    )
    with pytest.raises(ValidationError):
        ExtractedPageData(
            source_file="x.pdf",
            page_number=1,
            chunk_index=0,
            content="bad",
            bbox=[0.1, 0.2],
        )
