# CONTRACT_LOCK.md

前后端联调字段锁（给产品经理 Agent / 后端 Agent / 前端开发）

## 全局开关

- `VITE_STRICT_BACKEND_CONTRACT=true`
  - 开启后：
    - REST envelope 缺字段会直接抛错
    - WS payload 不符合 schema 会显示 `Contract Error`
    - 前端不走 fallback

---

## REST 契约锁

### 1) `POST /api/maidx/extract`

### Request
```json
{
  "request_id": "uuid",
  "action": "extract",
  "payload": {
    "file_name": "Q3_Revenue_Report.pdf",
    "schema": [
      { "name": "Management Fee", "description": "annual fee ratio", "type": "number", "required": false }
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

### Response Envelope (required)
```json
{
  "ok": true,
  "request_id": "uuid",
  "timestamp": "ISO-8601",
  "data": {
    "headers": [],
    "rows": [],
    "json": [],
    "docling_blocks": [],
    "extracted_pages": []
  },
  "error": null
}
```

### 2) `GET /api/knowledge/graph`

Response `data` 必须包含：
- `nodes: []`
- `edges: []`
- `graph_version?: number`

---

## WebSocket 契约锁

### 1) `/ws/realtime/audio`

### Client -> Server
```json
{
  "request_id": "uuid",
  "action": "audio_chunk",
  "payload": {
    "session_id": "session-1",
    "chunk_id": "chunk-1",
    "audio_base64": "....",
    "audio_offset_ms": 1200,
    "mime_type": "audio/webm;codecs=opus",
    "sample_rate": 16000,
    "channels": 1
  }
}
```

### Server -> Client (required data fields)
- `segment_id: string`
- `transcript: string`
- `translation: string`
- `start_ms: number`
- `end_ms: number`

### 2) `/ws/knowledge/updates`

Envelope `data` required:
- `event: "node_upsert" | "edge_upsert" | "snapshot_replace"`
- `graph_version: number`
- `nodes: []`
- `edges: []`

---

## 当前前端已消费字段

- `src/services/api.ts`
- `src/services/wsRealtime.ts`
- `src/services/wsKnowledge.ts`

如后端字段有变更，请先在本文件更新，再同步改前端解析逻辑。
