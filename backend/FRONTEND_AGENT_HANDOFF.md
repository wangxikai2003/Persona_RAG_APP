# Frontend Agent Handoff (Backend Contracts)

This document is for parallel coordination with the frontend agent.

## 1) Realtime audio stream

- **WebSocket URL**: `/ws/realtime/audio`
- **Session bootstrap**: `POST /api/realtime/session/create`
- **Session bootstrap success example**（以当前 `POST /api/realtime/session/create` 为准；`sample_rate` 来自请求体 `payload.sample_rate`，默认 16000）
  ```json
  {
    "ok": true,
    "request_id": "req-session-1",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {
      "session_id": "meeting-1",
      "ws_url": "/ws/realtime/audio",
      "rtc_config": {
        "codec": "opus_webm",
        "frame_ms": 200,
        "sample_rate": 16000,
        "channels": 1,
        "mime_type": "audio/webm;codecs=opus",
        "transport": "websocket",
        "pcm16_notes": "Browser capture uses encoded WebM/Opus blobs; decoding to PCM16 for ASR is backend responsibility when required."
      }
    },
    "error": null
  }
  ```
- **Heartbeat**: send `{ action: "ping" }` on same WS, server returns `{ data: { event: "pong" } }`
- **Client -> Server**
  ```json
  {
    "request_id": "uuid",
    "action": "audio_chunk",
    "payload": {
      "session_id": "session-1",
      "chunk_id": "chunk-100",
      "audio_base64": "<base64>",
      "audio_offset_ms": 48200,
      "mime_type": "audio/webm;codecs=opus",
      "sample_rate": 16000,
      "channels": 1,
      "audio_encoding": "webm_opus"
    }
  }
  ```
  - `audio_encoding` 可选，默认 **`webm_opus`**（与浏览器 `MediaRecorder` WebM/Opus 轨一致）；服务端 telemetry 会合并该字段。
- **Anchor upsert (Tiptap onUpdate)**
  ```json
  {
    "request_id": "uuid",
    "action": "note_anchor_upsert",
    "payload": {
      "session_id": "session-1",
      "document_id": "note-doc-1",
      "audio_offset_ms": 48200,
      "anchor_id": "a-1",
      "note_text": "Manual note from editor",
      "source": "tiptap_on_update"
    }
  }
  ```
- **Server -> Client (audio_chunk success)**
  ```json
  {
    "ok": true,
    "request_id": "uuid",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {
      "event": "transcript.final",
      "ack": {
        "session_id": "session-1",
        "accepted_chunk_id": "chunk-100",
        "server_offset_ms": 48200,
        "queue_size": 0
      },
      "segment": {
        "session_id": "session-1",
        "segment_id": "seg-1",
        "transcript": "hello world",
        "translation": "你好，世界",
        "speaker": "SPEAKER_A",
        "start_ms": 48000,
        "end_ms": 49200
      },
      "telemetry": {
        "provider": "...",
        "audio_encoding": "webm_opus"
      }
    },
    "error": null
  }
  ```
- **Server -> Client (note_anchor_upsert success)**
  ```json
  {
    "ok": true,
    "request_id": "uuid",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {
      "event": "note.anchor.accepted",
      "session_id": "session-1",
      "document_id": "note-doc-1",
      "audio_offset_ms": 48200,
      "anchor_id": "a-1",
      "note_text": "Manual note from editor",
      "source": "tiptap_on_update"
    },
    "error": null
  }
  ```
- **Server -> Client (error example)**
  ```json
  {
    "ok": false,
    "request_id": "uuid",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {},
    "error": {
      "code": "VALIDATION_ERROR",
      "message": "Invalid realtime payload",
      "detail": {
        "errors": [
          { "loc": ["payload", "chunk_id"], "msg": "Field required" }
        ]
      }
    }
  }
  ```

## 2) MAIDX extraction

- **POST** `/api/maidx/extract`
- **Upload mode**: `POST /api/maidx/extract/upload` (`multipart/form-data`)
  - fields:
    - `request_id` (string)
    - `schema_json` (JSON string array of schema fields)
    - `file` (uploaded PDF/document)
- **Request**
  ```json
  {
    "request_id": "uuid",
    "action": "extract",
    "payload": {
      "file_name": "Q3_Revenue_Report.pdf",
      "schema": [
        { "name": "Management Fee", "description": "annual fee ratio", "type": "number", "required": false },
        { "name": "Fund Manager", "description": "manager name", "type": "string", "required": true }
      ],
      "options": {
        "ocr_mode": "auto",
        "include_docling_blocks": true,
        "include_extracted_pages": true,
        "chunk_size": 1200,
        "chunk_overlap": 120
      }
    }
  }
  ```

- **Response data**
  - `headers: string[]`
  - `rows: string[][]`
  - `json: Record<string, unknown>[]`
  - `docling_blocks: DoclingBlock[]`
  - `extracted_pages: ExtractedPageData[]`

- **Job status endpoints**
  - `GET /api/maidx/jobs` -> all jobs for dashboard/panel
  - `GET /api/maidx/jobs/{job_id}` -> single job lifecycle status
- **Extract response now includes**
  - `job_id`
  - `job_status`
  - `job_status_url`
- **Success example**
  ```json
  {
    "ok": true,
    "request_id": "uuid",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {
      "headers": ["Management Fee", "Fund Manager"],
      "rows": [["1.0", "mock_Fund Manager"]],
      "json": [{ "Management Fee": 1.0, "Fund Manager": "mock_Fund Manager" }],
      "docling_blocks": [],
      "extracted_pages": [
        {
          "source_file": "Q3_Revenue_Report.pdf",
          "page_number": 1,
          "chunk_index": 0,
          "content": "{...}",
          "metadata": { "source": "docling+dynamic_schema" }
        }
      ],
      "warnings": []
    },
    "error": null
  }
  ```
- **Error example**
  ```json
  {
    "ok": false,
    "request_id": "uuid",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {},
    "error": {
      "code": "VALIDATION_ERROR",
      "message": "schema must contain at least one field"
    }
  }
  ```

## 3) Knowledge graph updates

- **Snapshot**: `GET /api/knowledge/graph`
- **WebSocket**: `/ws/knowledge/updates`
- **Heartbeat**: send text `ping`, server returns JSON envelope with `{ data: { event: "pong", source: "knowledge_ws" } }`
- **Incremental event payload**
  - `event: "node_upsert" | "edge_upsert" | "snapshot_replace"`
  - `source: "ExtractedPageData"`
  - `graph_version: number`
  - `nodes: KnowledgeNode[]`
  - `edges: KnowledgeEdge[]`
  - `KnowledgeEdge` canonical fields: `source`, `target` (legacy input aliases `from` / `to` accepted by backend)
- **REST snapshot success example**
  ```json
  {
    "ok": true,
    "request_id": "req-graph-1",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {
      "event": "snapshot_replace",
      "source": "ExtractedPageData",
      "graph_version": 12,
      "nodes": [
        {
          "id": "increment-demo.pdf-row-0-12",
          "label": "increment-demo.pdf#1",
          "type": "document",
          "summary": "{...}",
          "source_ref": "increment-demo.pdf",
          "metadata": {
            "source_file": "increment-demo.pdf",
            "page_hint": 1
          }
        }
      ],
      "edges": []
    },
    "error": null
  }
  ```
- **REST snapshot error example**
  ```json
  {
    "ok": false,
    "request_id": "req-graph-1",
    "timestamp": "2026-05-01T13:30:00+00:00",
    "data": {},
    "error": {
      "code": "SNAPSHOT_FAILED",
      "message": "Failed to load knowledge graph snapshot"
    }
  }
  ```

## 3.1) Knowledge WebSocket snapshot resync (Gate-3)

- **目的**：重连或与 REST 对账时，拉取 **与 `GET /api/knowledge/graph` 完全一致** 的 `data`（无需新开 HTTP）。
- **握手**：连接后首帧即为 **`snapshot_replace`** RORO（与 REST `data` 同构）。
- **心跳**：文本帧发送 **`ping`** → 服务端返回 **`pong`**（`data.source === "knowledge_ws"`）。
- **显式快照**（文本帧发送 JSON 字符串，等价于浏览器 `WebSocket.send(JSON.stringify(...))`）：
  ```json
  {
    "request_id": "client-correlation-id",
    "action": "snapshot_request",
    "payload": {}
  }
  ```
  - **`action` 别名**：`graph_resync`、`resync`、`knowledge_snapshot_request` 等价。
  - **成功**：`ok: true`，`data` 与当场 REST 图谱快照一致；**`request_id` 回显客户端**。
  - **失败**：`ok: false` —— 非法 JSON → `VALIDATION_ERROR`；未知 `action` → `VALIDATION_ERROR`（`detail.allowed_actions`）；非 `{` 开头文本 → `BAD_ENVELOPE`。
- **与 Realtime 语义差异**：Realtime 未知 `action` 用 **`UNSUPPORTED_ACTION`**；Knowledge 未知 client JSON `action` 用 **`VALIDATION_ERROR`**（后端契约测试已锁定）。

## 3.2) Realtime note anchor update action

- For Tiptap `onUpdate`, frontend should send:
  - `action: "note_anchor_upsert"`
  - `payload` shape (snake_case):
    - `session_id`
    - `document_id`
    - `audio_offset_ms`
    - `anchor_id?`
    - `note_text?`
    - `source` (`"tiptap_on_update"` by default)

## 4) RORO envelope

- Every REST and WebSocket message should follow:
  - `ok: boolean`
  - `request_id: string`
  - `timestamp: string`
  - `data: object`
  - `error: { code, message, detail? } | null`

## 5) Contract discovery

- `GET /api/contracts/openapi` returns current OpenAPI schema in RORO envelope.

## 6) Database management APIs

- **Create**: `POST /api/db/create`
  - request envelope:
    ```json
    {
      "request_id": "req-db-create-1",
      "action": "db_create",
      "payload": {
        "name": "Private Equity KB",
        "description": "PE contracts and fund docs",
        "embedding_model": "Qwen/Qwen3-Embedding-8B"
      }
    }
    ```
  - success:
    ```json
    {
      "ok": true,
      "request_id": "req-db-create-1",
      "timestamp": "2026-05-01T13:30:00+00:00",
      "data": {
        "database": {
          "database_id": "db-123abc456def",
          "name": "Private Equity KB",
          "description": "PE contracts and fund docs",
          "embedding_model": "Qwen/Qwen3-Embedding-8B",
          "document_count": 0,
          "documents": []
        }
      },
      "error": null
    }
    ```
  - duplicate-name error:
    ```json
    {
      "ok": false,
      "request_id": "req-db-create-2",
      "timestamp": "2026-05-01T13:30:00+00:00",
      "data": {},
      "error": {
        "code": "DB_ALREADY_EXISTS",
        "message": "Database already exists"
      }
    }
    ```

- **List**: `GET /api/db/list?request_id=req-db-list-1`
  - success data: `{ "databases": DatabaseRecord[] }`

- **Detail**: `GET /api/db/detail?request_id=req-db-detail-1&database_id=db-123abc456def`
  - not found error code: `DB_NOT_FOUND`

- **Upload document**: `POST /api/db/upload`
  - request envelope:
    ```json
    {
      "request_id": "req-db-upload-1",
      "action": "db_upload",
      "payload": {
        "database_id": "db-123abc456def",
        "file_name": "factsheet.pdf"
      }
    }
    ```
  - success includes status transition fields:
    ```json
    {
      "ok": true,
      "request_id": "req-db-upload-1",
      "timestamp": "2026-05-01T13:30:00+00:00",
      "data": {
        "database_id": "db-123abc456def",
        "document": {
          "document_id": "doc-123abc456def",
          "file_name": "factsheet.pdf",
          "status": "indexed",
          "status_flow": ["uploaded", "parsed", "indexed"]
        },
        "status_flow": ["uploaded", "parsed", "indexed"],
        "database_document_count": 1,
        "database_updated_at": "2026-05-01T13:30:00+00:00"
      },
      "error": null
    }
    ```

- **MAIDX linkage**
  - `POST /api/maidx/extract` now accepts optional `payload.database_id`.
  - if `database_id` exists: extraction success updates DB `document_count/updated_at/last_extract_at`.
  - if missing DB: returns `DB_NOT_FOUND`.
