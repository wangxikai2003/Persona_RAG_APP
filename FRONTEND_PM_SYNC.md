# FRONTEND_PM_SYNC.md

## 当前前端联调状态（给产品经理 Agent + 后端 Agent）

前端已切换到后端 handoff 契约优先：

- Realtime WS：`/ws/realtime/audio`
- MAIDX REST：`POST /api/maidx/extract`
- Knowledge Snapshot：`GET /api/knowledge/graph`
- Knowledge WS：`/ws/knowledge/updates`

并且保留了 mock fallback，后端未就绪时页面仍可演示。

---

## 前端已实现的关键行为

1. **协作台实时流**
   - 浏览器麦克风采集并分片发送（200ms，与 `webrtcCapture` 一致）
   - 每个 chunk 发送结构：
     - `request_id`
     - `action: "audio_chunk"`
     - `payload.audio_base64`
     - `payload.audio_offset_ms`
   - Tiptap 编辑器 onUpdate 会发送 `note.anchor.upsert`（可用于时间锚点持久化）

2. **MAIDX 动态解析**
   - 前端先执行动态字段构建（当前是前端态准备）
   - 调用 `/api/maidx/extract`
   - 将 `docling/extracted_pages` 渲染到 side-by-side 组件（PDF片段 + 结构化表）

3. **3D 知识图谱**
   - 使用 `3d-force-graph` 渲染主图
   - 通过 `/ws/knowledge/updates` 消费增量事件：
     - `node_upsert`
     - `edge_upsert`
     - `snapshot_replace`

---

## 需要后端确认的最终字段（高优先）

1. **Realtime WS 返回**
   - 当前前端适配字段：
     - `data.segment_id`
     - `data.transcript`
     - `data.translation`
     - `data.speaker`
     - `data.start_ms`, `data.end_ms`

2. **MAIDX 提取返回**
   - 当前前端消费字段：
     - `headers`, `rows`, `json`
     - `docling_blocks?`
     - `extracted_pages?`（用于左侧预览）

3. **Knowledge Snapshot/WS**
   - Snapshot:
     - `nodes[]` + `edges[]`
   - WS:
     - `event`
     - `graph_version`
     - `nodes[]`
     - `edges[]`

---

## DeepInfra 嵌入模型策略（已在前端暴露）

- 默认值：`Qwen/Qwen3-Embedding-8B`
- 前端允许用户输入覆盖值并随解析请求提交。

---

## 建议后端下一步（联调效率最高）

1. 先保证 `/api/maidx/extract` 可返回最小可用数据（headers/rows/json）。
2. 再补 `extracted_pages`，前端 side-by-side 体验立刻完整。
3. 最后连通两个 WS（realtime + knowledge）做端到端演示。
