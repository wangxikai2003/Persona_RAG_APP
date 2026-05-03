from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_healthz_returns_roro_shape() -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert "data" in payload


def test_knowledge_graph_snapshot_endpoint() -> None:
    response = client.get("/api/knowledge/graph", params={"request_id": "req-graph"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["ok"] is True
    assert payload["request_id"] == "req-graph"
    assert "nodes" in payload["data"]
    assert "edges" in payload["data"]


def test_realtime_ws_audio_chunk_flow() -> None:
    with client.websocket_connect("/ws/realtime/audio") as ws:
        ws.send_json(
            {
                "request_id": "req-1",
                "action": "audio_chunk",
                "payload": {
                    "session_id": "session-1",
                    "chunk_id": "chunk-1",
                    "audio_base64": "AAAA",
                    "audio_offset_ms": 1000,
                    "mime_type": "audio/webm;codecs=opus",
                    "sample_rate": 16000,
                    "channels": 1,
                },
            }
        )
        pending = ws.receive_json()
        assert pending["ok"] is True
        assert pending["request_id"] == "req-1"
        assert pending["data"]["event"] == "transcript.pending"
        assert pending["data"]["chunk_id"] == "chunk-1"
        final = ws.receive_json()
        assert final["ok"] is True
        assert final["request_id"] == "req-1"
        assert final["data"]["event"] == "transcript.final"
