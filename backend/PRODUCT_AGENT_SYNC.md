# Product Agent Sync Notes

## Agent 职责边界（避免后端 Agent 「越界」做前端）

- **后端 Agent** 本职工作仅限：`APP/backend/**`（模型、路由、WS、pytest），以及 **`APP/backend/FRONTEND_AGENT_HANDOFF.md`**（与前端并行的契约快照；后端变更契约时需同步更新）。**不应**批量修改 `APP/src/**`、`APP/vite.config.ts`、`package.json`，也不应单独把「跑一次 `npm run build`/`npm test`」当作自己的门禁完成条件。
- **前端 Agent** 负责：`APP/src/**` 与前端构建/ Vitest。
- **`scripts/dev-smoke.sh`** 为 **测试 Agent / CI / PM 指派的全栈门禁**，等价于后端 pytest + 前端 build + Vitest；**不是**后端 Agent 的默认必跑脚本。后端 Agent 自验只需要：`cd APP/backend && pytest`。

## Current Backend Delivery (Implemented)

1. RORO envelope for REST and WebSocket payloads.
2. Realtime collaboration contracts:
   - `POST /api/realtime/session/create`
   - `WS /ws/realtime/audio` (`audio_chunk`, `note_anchor_upsert`)
3. MAIDX extraction contract:
   - `POST /api/maidx/extract`
   - Dynamic schema validation via `pydantic.create_model`
4. Knowledge graph contracts:
   - `GET /api/knowledge/graph`
   - `WS /ws/knowledge/updates`
   - Incremental `node_upsert` pushed after extraction write.
5. Productized upload extraction:
   - `POST /api/maidx/extract/upload` for direct file upload workflows.
6. WS reliability:
   - `ping/pong` heartbeat added for realtime and knowledge sockets.
   - Knowledge 增量：`GraphStreamService.broadcast` 对订阅端 **`asyncio.gather` 并行发送**，多 Tab 场景降低广播尾部延迟。
7. Extraction lifecycle visibility:
   - `GET /api/maidx/jobs`
   - `GET /api/maidx/jobs/{job_id}`
   - Status values: `running`, `succeeded`, `failed`
8. Contract and integration operability:
   - `POST /api/contracts/openapi/export` to persist a static OpenAPI snapshot for frontend type generation.
9. Safe telemetry for remote adapters:
   - Realtime and MAIDX now include non-sensitive provider/fallback telemetry (`provider`, `remote_enabled`, `fallback_reason`).
10. Realtime 载荷边界（Phase 1 / pytest 回归）：
    - `note_anchor_upsert`：`note_text` ≤ 200 000、`anchor_id`/id 类字段 ≤ 320，`audio_offset_ms` ≤ 86 400 000；超出返回 **`VALIDATION_ERROR`**，且 **`error.detail.errors`** 为 Pydantic 校验明细（与 WS 路径一致）。
    - `audio_chunk`：同上 `audio_offset_ms` 上界；`sample_rate` > 0、`channels` ≤ 32、`language_hint` ≤ 32；违反同上 **`VALIDATION_ERROR`**（见 `test_realtime_audio_chunk_*`、`test_realtime_note_anchor_rejects_audio_offset_above_day_cap`）。
11. **Assist / MAIDX 校验对齐（ pytest 覆盖）**：`POST /api/assist/chat` 要求 **`action === assist_chat`**、`messages` 为非空数组，每条为对象且 **`role ∈ {system,user,assistant}`**、**`content` 为非空字符串**（前后空白会拒绝）；条目形态错误时在 **`error.detail`** 中带 **`index`**。`POST /api/maidx/extract` 的 **`schema[].type`** 仅允许产品与抽取层已锁类型（当前 `string|number|boolean|date`）；非法组合返回 **`VALIDATION_ERROR`** 且 **`error.detail.errors`** 为 Pydantic 校验明细。
12. **MAIDX upload / Knowledge retrieve**：`POST /api/maidx/extract/upload` 若 **`schema_json` 非合法 JSON** 或条目无法通过 **`SchemaField`** 校验 → **`VALIDATION_ERROR`**，`detail.reason`（JSON 语法类）或由下游校验兜底；空 **`[]`** schema → **`schema must contain at least one field`**；绑定 **`database_id`** 不存在 → 与 JSON extract 一致的 **`DB_NOT_FOUND`**。**`POST /api/knowledge/retrieve`**：`top_k` 缺省 **`8`**；若显式提供则必须为可解析整数且 **`1 ≤ top_k ≤ 32`**（与 `VectorStoreService.retrieve_chunks` 上界对齐），否则 **`VALIDATION_ERROR`**（`detail` 含 **`min/max`**）。
13. **PM P0 / Phase 2–3 后端对齐**：
    - **Knowledge 快照一致性**：`GET /api/knowledge/graph` 与 **`WS /ws/knowledge/updates` 握手首包** 的 **`data` 对象须逐字段一致**（`event/source/graph_version/nodes/edges`）；**`snapshot_replace` 广播**（如节点删除后）与 REST 使用同一 **`source: ExtractedPageData`**，避免与首包漂移。
    - **MAIDX schema 重复名**：`ExtractPayload` 拒绝 **忽略大小写与首尾空白后冲突** 的多个 `name`，返回 **`VALIDATION_ERROR`** + Pydantic **`detail.errors`**（错误类型 **`schema_duplicate_field_names`**）。
    - **增量帧批处理语义**：单次抽取任务在行内仍会 bump `graph_version`，但 **`node_upsert` 仅广播一帧**，合并本任务产生的全部 nodes/edges；WS 仍以 `asyncio.gather` 对客户并行下发。
14. **Knowledge WS 显式重同步（Gate-3 / PM P0）**：除纯文本 **`ping`** 外，客户端可发送 **与 REST 同构的 RORO JSON**（`RequestEnvelope`），**`action` ∈ {`snapshot_request`, `graph_resync`, `resync`, `knowledge_snapshot_request`}**，服务端在同一 socket 上下发一条 **`snapshot_replace`**，且 **`data` 与当场 `GET /api/knowledge/graph` 完全一致**。**非法 JSON / 缺少 `action` / 未知 `action` / 非 `{` 开头文本** → 返回 **`ok:false`**（分别为 **`VALIDATION_ERROR`** 或 **`BAD_ENVELOPE`**），不再静默丢弃。

## Coordination Checklist (PM + Frontend Agent + 测试 Agent)

- 全栈一键冒烟（**非后端 Agent 默认职责**）：`scripts/dev-smoke.sh`（pytest + `npm run build` + Vitest），由测试/CI 或在 PM 明确要求时执行；后端日常只需 `pytest`。
- Phase 0（错误显式化，默认 strict）：前端 `assertBackendEnvelope` 校验 `error` 与 `ok` 一致；失败抛 `ApiContractError`（含 `code` / `request_id`）。已移除「DB 列表失败则改拉 jobs」「`db_upload` 失败则改 `extract/upload`」等吞错路径；`VITE_STRICT_BACKEND_CONTRACT=false` 时仍保留部分旧 fallback（如本地 mock 图快照）。
- Realtime tab:
  - Wire WebRTC chunk sender to `audio_chunk`（必填/默认 `audio_encoding: webm_opus`，与浏览器 WebM/Opus 轨一致）；会话级提示仅消费 **`rtc_config`**（camelCase `rtcConfig` 仅在服务端异常时兼容解析）。
  - Wire Tiptap `onUpdate` to `note_anchor_upsert`.
  - Session 创建/采集链路失败时在 UI 明示 `ApiContractError.code`（及部分 `request_id`）；编辑器失焦草稿锚点防抖上送以降低 WS 抖动。
- Extracted Tasks：可点击的 Note 行与左侧时间轴 **`selectedNoteId` 同步高亮**（`aria-current`），新打点自动选中对应任务行，闭环「任务列表 ↔ 回放定位」可见性（Phase 4）。
- MAIDX tab:
  - Send dynamic schema to `/api/maidx/extract`.
  - `PdfSideBySide` 三栏：页级文本｜Docling blocks（按页分组；块带 `meta` 时展示 parent/reading_order 等拓扑行）｜表格 + `json[]`；列表/抽取/Assist 错误统一展示后端 `error.code`。
- Knowledge tab:
  - Initial graph from `/api/knowledge/graph`.
  - Subscribe to `/ws/knowledge/updates` for incremental nodes.
  - 重连或对账时可选：在 WS 文本帧发送 `{"request_id":"…","action":"snapshot_request","payload":{}}`（或 `graph_resync` / `resync`）拉齐 **与服务端 REST 完全一致** 的 `snapshot_replace`；失败帧展示 **`error.code`**。
  - `graph.batch` 全量替换本地图；`node_upsert` / `link_upsert` 仅在 **`graph_version` 严格大于** 当前已应用版本时合并；REST 首包失败与重连 `resync` 错误在侧栏展示 **`error.code`**；重连拉 REST 后状态行展示 **`REST vN`**，若快照版本低于断开前本地版本则附加 **「以服务快照为准」** 提示。
- WebSocket：
  - Realtime / Knowledge 在收到 `ok:false` 的 JSON 帧时，将 **`error.code`** / `message`（及截断的 `request_id`）拼入契约错误回调字符串，便于 Tab 状态行直接展示。

## Product Decisions Locked

- RORO mandatory for all responses.
- WebSocket as unified realtime protocol (no SSE mix for now).
- Dynamic field types currently: `string`, `number`, `boolean`, `date`.
- Embedding config defaults:
  - Base URL: `https://api.deepinfra.com/v1/openai/embeddings`
  - Model: `Qwen/Qwen3-Embedding-8B`
  - Fallback: `BAAI/bge-m3`
