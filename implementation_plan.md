# implementation_plan.md

## 1) 目标与范围

以 `proposal.pdf` 为蓝图，在 `APP` 中完成与参考项目的深度集成：

- 前端：Vue 3，样式严格对齐 `UI design.png` 与 `Kai_RAGAgent_Frontend` 的交互结构。
- 后端：由协作 Agent 在 `APP` 中实现 FastAPI 服务层，并与前端按统一契约联调。
- 核心能力：
  1. 协作台实时流（WebRTC + WebSocket + 时间锚点）
  2. MAIDX 动态解析（Pydantic 动态 Schema + side-by-side 预览）
  3. 3D 知识图谱（3d-force-graph + 增量推送）
- 强制约束：
  - 全链路采用 **RORO**（Receive an Object, Return an Object）
  - PDF 提取优先使用 `RAG Agent 使用说明.PDF` 中 DeepInfra 嵌入模型配置

---

## 2) 当前代码基线（已确认）

### 前端现状（`APP/src`）

- 已有页面骨架：
  - `tabs/RealtimeTab.vue`
  - `tabs/MaidxTab.vue`
  - `tabs/KnowledgeTab.vue`
- 已有基础 API 封装：
  - `services/api.ts`（目前有 mock fallback）
- 已有基础类型：
  - `types.ts`

### 后端现状（`APP`）

- 当前 `APP` 内尚无 FastAPI 工程目录（待创建）。

---

## 3) 集成架构与契约（RORO）

> 所有接口统一 `{ data, meta, error }` 响应壳；请求也统一对象入参。

### 3.1 通用 RORO 包装

- Request（示例）
```json
{
  "data": { "...": "..." },
  "meta": { "requestId": "uuid", "clientTs": 0 }
}
```

- Response（示例）
```json
{
  "data": { "...": "..." },
  "meta": { "requestId": "uuid", "serverTs": 0 },
  "error": null
}
```

### 3.2 实时协作（WebRTC/WS）

- `POST /api/realtime/session.create`
  - 入参：`{ meetingId, langHints, diarization, sampleRate }`
  - 出参：`{ sessionId, wsUrl, rtcConfig }`
- `WS /ws/realtime/{sessionId}`
  - 上行消息：
    - `audio.chunk.append`：`{ chunkId, pcmBase64, offsetMs }`
    - `note.anchor.upsert`：`{ noteId, text, offsetMs, docVersion }`
  - 下行消息：
    - `transcript.partial`：`{ segmentId, offsetMs, text, lang, speaker }`
    - `transcript.final`：`{ segmentId, startMs, endMs, text, translation }`
    - `agent.hint`：`{ type, payload }`

### 3.3 MAIDX 动态解析

- `POST /api/maidx/schema.build`
  - 入参：`{ fields: [{ name, type, description, required }] }`
  - 出参：`{ schemaId, normalizedFields }`
- `POST /api/maidx/parse.start`
  - 入参：`{ schemaId, fileId, parser: { docling: true, ocr: true, embedModel } }`
  - 出参：`{ jobId }`
- `GET /api/maidx/parse.result`
  - 入参：`{ jobId }`
  - 出参：`{ status, pages, tableData, extractedRows, confidence }`
  - `pages` 用于前端左侧 PDF 页预览高亮，`tableData` 用于右侧结构化表格。

### 3.4 知识图谱增量更新

- `GET /api/knowledge/graph.snapshot`
  - 入参：`{ graphId }`
  - 出参：`{ nodes, links, version }`
- `WS /ws/knowledge/{graphId}`
  - 下行消息：
    - `graph.node.upsert`：`{ node, version }`
    - `graph.link.upsert`：`{ link, version }`
    - `graph.batch`：`{ nodes, links, version }`
  - 触发源：ChromaDB 写入新的 `ExtractedPageData` 后发布事件。

---

## 4) 多文件变更计划

## Phase A（先实施，待你确认后启动）后端 Pydantic 模型层

> 按你要求：先做后端模型层，再做前端对接。此阶段由后端 Agent 主导，我负责接口契约与前端预适配。

### 新增（建议）

- `APP/backend/main.py`
- `APP/backend/core/roro.py`（统一 RORO 包装）
- `APP/backend/models/common.py`
- `APP/backend/models/realtime.py`
- `APP/backend/models/maidx_dynamic.py`（`pydantic.create_model`）
- `APP/backend/models/knowledge.py`
- `APP/backend/routes/realtime.py`
- `APP/backend/routes/maidx.py`
- `APP/backend/routes/knowledge.py`
- `APP/backend/services/sensevoice_stream.py`
- `APP/backend/services/docling_service.py`
- `APP/backend/services/chroma_event_bus.py`
- `APP/backend/config/deepinfra.py`（嵌入模型优先配置）
- `APP/backend/requirements.txt`

### 关键实现点

1. 动态 Schema：
   - `create_model("DynamicExtractSchema", **field_definitions)`
   - 每个字段支持 `type/required/description/default`
2. RORO 中间件：
   - 统一请求解析与响应包装
3. SSE/WS 推送：
   - 实时字幕 & 知识图谱增量都采用长连接
4. DeepInfra 优先级：
   - 配置项优先从环境变量读取；
   - 无配置则回退本地默认（并在 `meta` 标注 degraded）。

---

## Phase B（后端模型完成后）前端对接与 UI 精准还原

### 新增/改造文件

- `APP/src/services/api.ts`（改为严格 RORO 客户端 + 类型守卫）
- `APP/src/services/wsRealtime.ts`（实时流消息通道）
- `APP/src/services/wsKnowledge.ts`（图谱增量通道）
- `APP/src/services/webrtcCapture.ts`（WebRTC/AudioWorklet 分片）
- `APP/src/editor/tiptap.ts`（Tiptap 编辑器与 anchor 扩展）
- `APP/src/editor/extensions/AnchorOffset.ts`
- `APP/src/components/PdfSideBySide.vue`（左 PDF 右结构化表）
- `APP/src/components/ForceGraph3D.vue`（`3d-force-graph` 封装）
- `APP/src/tabs/RealtimeTab.vue`（接入实时 WS + Tiptap）
- `APP/src/tabs/MaidxTab.vue`（动态 schema 表单 + side-by-side）
- `APP/src/tabs/KnowledgeTab.vue`（3D 图 + 增量更新）
- `APP/src/types.ts`（补齐 RORO、WS 事件、作业状态类型）
- `APP/src/style.css`（按 `UI design.png` 做像素级微调）

### 依赖新增（前端）

- `@tiptap/vue-3`
- `@tiptap/starter-kit`
- `3d-force-graph`
- `three`
- `pdfjs-dist`
- `zod`（可选，用于 RORO 响应校验）

---

## 5) 执行顺序（门禁）

1. **Gate-1（你确认本计划）**
2. **Gate-2（后端模型层完成）**
   - 至少可联通：
     - `/api/maidx/schema.build`
     - `/api/maidx/parse.start`
     - `/api/maidx/parse.result`
3. **Gate-3（前端接入实时流）**
   - Realtime 页可收到 `transcript.partial/final`
   - note 的 `offsetMs` 在 Tiptap 文档状态可追踪
4. **Gate-4（图谱增量联调）**
   - 3D 图可实时新增节点/边
5. **Gate-5（视觉验收）**
   - 与 `UI design.png` 做逐项对齐验收

---

## 6) 验收清单（Definition of Done）

- Realtime：
  - 音频分片上送，实时字幕回填，笔记锚点可回放定位
- MAIDX：
  - 动态字段 -> 动态模型 -> 结构化结果（表格+JSON）完整闭环
- Knowledge：
  - 初始快照 + 增量推送稳定，图谱节点实时增长
- 规范：
  - 全接口 RORO
  - DeepInfra 嵌入模型优先策略可配置
  - 样式对齐 `UI design.png`

---

## 7) 风险与缓解

- WebRTC 浏览器差异：先以 `MediaRecorder/AudioWorklet` 兼容路径兜底。
- 3D 图性能：节点超阈值时启用聚合/采样渲染。
- 动态 Schema 复杂度：增加字段类型白名单与校验错误回显。
- 长连接稳定性：实现心跳、断线重连、版本号重放策略。
